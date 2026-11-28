import json

import pytest

from ridgeline_quote_desk.adapters.review import ManualOnlyError
from ridgeline_quote_desk.schemas import RawRFQ, RFQContext
from ridgeline_quote_desk.stages import validate

GOOD = {
    "customer_name": "Mesa Fabrication",
    "contact_name": "Luis Ortega",
    "contact_email": "lortega@mesafab.example",
    "lines": [
        {"line": 1, "as_written": "20 ea 6204-2RS bearings", "quantity": 20, "unit": "EA",
         "part_number": None, "description": "6204-2RS bearing", "ambiguity": None},
        {"line": 2, "as_written": "Same grease cartridges as last order, 2 cases", "quantity": 2, "unit": "CS",
         "part_number": None, "description": "grease cartridges", "ambiguity": "Refers to a previous order"},
    ],
    "non_item_rows": [],
}


def ctx_with(extracted, text="x"):
    return RFQContext(rfq_id="rfq_x", raw=RawRFQ(rfq_id="rfq_x", source="s", content_type="txt", text=text),
                      extracted=extracted)


def test_valid_rfq_with_line_level_issue_keeps_flowing(services):
    ctx = validate.run(ctx_with(GOOD), services)
    assert ctx.status == "in_progress" and ctx.customer.customer_id == "C1003"
    assert not ctx.lines[0].needs_review
    assert ctx.lines[1].needs_review and "needs_human_review" in ctx.lines[1].flags
    assert ctx.flag_count == 1 and len(ctx.review_packets) == 1
    packet = json.loads(open(ctx.review_packets[0]).read())
    assert packet["resubmittable"] and packet["issues"][0]["code"] == "ambiguous_item"


def test_clean_rfq_writes_no_packet(services):
    clean = {**GOOD, "lines": GOOD["lines"][:1]}
    ctx = validate.run(ctx_with(clean), services)
    assert ctx.flag_count == 0 and ctx.review_packets == [] and ctx.status == "in_progress"


@pytest.mark.parametrize("extracted,code", [
    (None, "no_content"),
    ({"customer_name": "Mesa", "lines": [{"line": 1}]}, "schema_invalid"),
    ({**GOOD, "lines": []}, "no_lines"),
])
def test_blocking_issues_halt(services, extracted, code):
    ctx = validate.run(ctx_with(extracted), services)
    assert ctx.status == "held_for_review" and ctx.halted
    assert any(i.code == code and i.blocking for i in ctx.issues)


def test_missing_quantity_and_unknown_customer(services):
    bad = {**GOOD, "customer_name": "Unknown Rockets Inc", "contact_email": None,
           "lines": [{**GOOD["lines"][0], "quantity": None}]}
    ctx = validate.run(ctx_with(bad), services)
    codes = {i.code for i in ctx.issues}
    assert {"missing_quantity", "unknown_customer"} <= codes and ctx.customer is None


def test_flag_limit_makes_file_manual_only(services):
    ctx = validate.run(ctx_with(None), services)  # flag 1 -> resubmittable
    assert ctx.status == "held_for_review" and ctx.flag_count == 1
    ctx = validate.run(ctx, services, resubmission=True)  # flag 2 -> limit reached
    assert ctx.status == "manual_only" and ctx.flag_count == 2
    manual = json.loads(open(ctx.review_packets[-1]).read())
    assert manual["resubmittable"] is False and "/manual/" in ctx.review_packets[-1]
    with pytest.raises(ManualOnlyError):  # cannot be sent back any more
        validate.run(ctx, services, resubmission=True)


def test_lines_are_renumbered(services):
    odd = {**GOOD, "lines": [{**GOOD["lines"][0], "line": 7}]}
    assert validate.run(ctx_with(odd), services).lines[0].line == 1
