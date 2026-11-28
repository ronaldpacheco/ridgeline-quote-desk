"""End-to-end pipeline runs with a scripted fake LLM (no plan tokens, no model downloads)."""

import importlib.util
import json

from ridgeline_quote_desk.pipeline import resubmit, run_all
from tests.conftest import REPO, FakeLLM, make_services

_spec = importlib.util.spec_from_file_location("check_submission", REPO / "check_submission.py")
check_submission = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_submission)

RFQ01_EXTRACT = {
    "customer_name": "Mesa Fabrication", "contact_name": "Luis Ortega", "contact_email": "lortega@mesafab.example",
    "non_item_rows": [],
    "lines": [
        {"line": 1, "as_written": "20 ea 6204-2RS bearings", "quantity": 20, "unit": "EA", "part_number": None,
         "description": "6204-2RS deep groove ball bearing, rubber sealed", "ambiguity": None},
        {"line": 2, "as_written": "10 A42 v-belts", "quantity": 10, "unit": "EA", "part_number": None,
         "description": "A42 classic V-belt", "ambiguity": None},
        {"line": 3, "as_written": "RL159429 x 3", "quantity": 3, "unit": "EA", "part_number": "RL159429",
         "description": None, "ambiguity": None},
        {"line": 4, "as_written": "1/2-13 x 2\" grade 8 hex bolts, 2 boxes", "quantity": 2, "unit": "BX",
         "part_number": None, "description": "Hex cap screw 1/2-13 x 2 in grade 8, box", "ambiguity": None},
        {"line": 5, "as_written": "Same grease cartridges as last order, 2 cases", "quantity": 2, "unit": "CS",
         "part_number": None, "description": "grease cartridges, case",
         "ambiguity": "Refers to a previous order that is not in the request."},
    ],
}
EXPECTED = {1: "RL171482", 2: "RL112676", 4: "RL165435"}


def rag_handler(prompt, **_):
    items = json.loads(prompt.split(":\n", 1)[1])
    out = []
    for it in items:
        cands = [c["part_number"] for c in it["candidates"]]
        pn = EXPECTED.get(it["line"])
        if pn and pn in cands:
            out.append({"line": it["line"], "decision": "match", "part_number": pn, "alternatives": [],
                        "confidence": 0.93, "reason": "all specs match"})
        else:
            out.append({"line": it["line"], "decision": "ambiguous", "part_number": None,
                        "alternatives": cands[:2], "confidence": 0.3, "reason": "standard vs food-grade"})
    return {"items": out}


def pre_review_handler(prompt, **_):
    items = json.loads(prompt.split("Matched lines to check:\n", 1)[1])
    return {"items": [{"line": it["line"], "verdict": "pass", "reason": ""} for it in items]}


def quote_handler(**_):
    return {"greeting": "Hi Luis, thanks for the request.", "line_notes": [{"line": 3, "note": "Sold per box."}],
            "pending_summary": "Please confirm which grease you ordered last time.", "closing": "Valid 30 days."}


def fake_llm(extracted=RFQ01_EXTRACT, pre_review=pre_review_handler):
    return FakeLLM(extract=lambda **_: extracted, rag_select=rag_handler, pre_review=pre_review,
                   build_quote=quote_handler)


def test_full_pipeline_rfq01(settings):
    services = make_services(settings, fake_llm())
    [ctx] = run_all(services, ["rfq_01_email"])
    assert ctx.status == "complete"

    out_path = settings.path(settings.output["path"]) / "rfq_01_email.json"
    out = json.loads(out_path.read_text())
    fails, warns = check_submission._validate_output(out, "rfq_01_email")
    assert fails == [] and warns == []

    by_line = {ln["line"]: ln for ln in out["lines"]}
    assert out["customer_id"] == "C1003"
    assert by_line[1]["ridgeline_part_number"] == "RL171482" and by_line[1]["match_method"] == "description"
    assert by_line[3]["match_method"] == "ridgeline_part_number" and by_line[3]["unit"] == "BX"
    assert by_line[4]["ridgeline_part_number"] == "RL165435"
    assert by_line[5]["ridgeline_part_number"] is None and by_line[5]["needs_review"]

    quote = (settings.path(settings.output["quotes_path"]) / "rfq_01_email.md").read_text()
    assert "RL171482" in quote and "Subtotal" in quote and "grease" in quote
    assert ctx.quote.excluded_lines == [5]
    # RL159429 lists at $46.00 per box: 3 boxes = $138.00 (deterministic, not LLM-computed)
    assert next(q for q in ctx.quote.lines if q.line == 3).extended_price == 138.00


def test_pre_review_failure_is_raised_and_excluded_from_quote(settings):
    def fail_line_2(prompt, **_):
        items = json.loads(prompt.split("Matched lines to check:\n", 1)[1])
        return {"items": [{"line": it["line"], "verdict": "fail" if it["line"] == 2 else "pass",
                           "reason": "Belt size mismatch" if it["line"] == 2 else ""} for it in items]}

    services = make_services(settings, fake_llm(pre_review=fail_line_2))
    [ctx] = run_all(services, ["rfq_01_email"])
    line2 = ctx.line(2)
    assert line2.needs_review and "pre_review_failed" in line2.flags and "Belt size mismatch" in line2.notes
    assert 2 in ctx.quote.excluded_lines
    assert any(p.endswith("rfq_01_email.pre_review.json") for p in ctx.review_packets)


def test_unreadable_image_becomes_stub_output(settings):
    def vision_down(**_):
        raise RuntimeError("model unavailable")

    services = make_services(settings, FakeLLM(vision=vision_down))
    [ctx] = run_all(services, ["rfq_04_handwritten"])
    assert ctx.status == "held_for_review"
    out = json.loads((settings.path(settings.output["path"]) / "rfq_04_handwritten.json").read_text())
    fails, _ = check_submission._validate_output(out, "rfq_04_handwritten")
    assert fails == [] and out["lines"][0]["flags"] == ["stub"]


def test_extraction_error_holds_rfq_instead_of_crashing(settings):
    def llm_down(**_):
        raise RuntimeError("cli timeout")

    services = make_services(settings, FakeLLM(extract=llm_down))
    [ctx] = run_all(services, ["rfq_01_email"])
    assert ctx.status == "held_for_review"
    assert ctx.issues[-1].code == "stage_error" and "cli timeout" in ctx.issues[-1].message


def test_resubmit_corrected_packet(settings):
    services = make_services(settings, fake_llm())
    [ctx] = run_all(services, ["rfq_01_email"])
    packet_path = next(p for p in ctx.review_packets if p.endswith(".validate.json"))
    packet = json.loads(open(packet_path).read())

    # the human resolves the ambiguous grease line
    line5 = packet["extracted"]["lines"][4]
    line5.update(part_number="RL195561", ambiguity=None)
    open(packet_path, "w").write(json.dumps(packet))

    ctx2 = resubmit(packet_path, services)
    assert ctx2.flag_count == 1  # nothing flagged on resubmission
    assert ctx2.line(5).ridgeline_part_number == "RL195561" and not ctx2.line(5).needs_review
    assert ctx2.quote and 5 not in ctx2.quote.excluded_lines
