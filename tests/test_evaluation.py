"""Evaluation harness: perfect outputs score 1.0 and each kind of mistake is caught."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from ridgeline_quote_desk.cli import main
from ridgeline_quote_desk.evaluation import align, evaluate, render_report
from ridgeline_quote_desk.evaluation.harness import auto_accepted, should_review

from .conftest import DATA, REPO

KEY_DIR = DATA / "answer_key"
THRESHOLD = 0.7


def _perfect(key: dict) -> dict:
    """The output document a flawless pipeline would write for this answer key."""
    lines = []
    for k in key["lines"]:
        pn = k["expected_part_number"]
        lines.append({
            "line": k["line"], "as_written": k["as_written"], "quantity": k["quantity"], "unit": k["unit"],
            "ridgeline_part_number": pn, "match_method": k["match_method"],
            "confidence": 0.95 if pn else None, "needs_review": should_review(k), "flags": list(k["flags"]),
        })
    return {"rfq_id": key["rfq_id"], "customer_id": key["customer_id"], "lines": lines}


@pytest.fixture
def outputs(tmp_path: Path) -> dict[str, dict]:
    docs = {p.stem: _perfect(json.loads(p.read_text())) for p in sorted(KEY_DIR.glob("*.json"))}
    return docs


def _score(tmp_path: Path, docs: dict[str, dict]) -> dict:
    out = tmp_path / "outputs"
    out.mkdir(exist_ok=True)
    for f in out.glob("*.json"):
        f.unlink()
    for rfq_id, doc in docs.items():
        (out / f"{rfq_id}.json").write_text(json.dumps(doc))
    return evaluate(out, KEY_DIR, THRESHOLD)


def _line(doc: dict, n: int) -> dict:
    return next(ln for ln in doc["lines"] if ln["line"] == n)


def test_perfect_outputs_score_one(tmp_path, outputs):
    r = _score(tmp_path, outputs)
    m = r["additional_metrics"]
    assert (r["threshold"], r["extraction_accuracy"], r["match_precision"], r["match_recall"]) == (0.7, 1.0, 1.0, 1.0)
    assert m["counts"] == {"rfqs_scored": 3, "answer_key_lines": 19, "expected_part_numbers": 17,
                           "predicted_part_numbers": 17, "correct_part_numbers": 17, "lines_that_must_be_reviewed": 2}
    assert m["review_routing"]["recall"] == 1.0 and m["review_routing"]["false_alarm_rate"] == 0.0
    assert m["auto_accept"]["wrong_parts_auto_accepted"] == 0
    assert all(f["recall"] == 1.0 for f in m["flags"].values())
    assert m["errors"] == []


def test_wrong_part_auto_accepted_hits_precision_recall_and_safety(tmp_path, outputs):
    _line(outputs["rfq_02_clearwater"], 4)["ridgeline_part_number"] = "RL000001"
    r = _score(tmp_path, outputs)
    m = r["additional_metrics"]
    assert r["match_precision"] == round(16 / 17, 4)
    assert r["match_recall"] == round(16 / 17, 4)
    assert m["auto_accept"]["wrong_parts_auto_accepted"] == 1
    assert "auto-accepted" in m["errors"][0]["issues"][0]


def test_guessing_an_unmatchable_line_is_a_false_positive(tmp_path, outputs):
    ln = _line(outputs["rfq_01_email"], 5)
    ln.update(ridgeline_part_number="RL123456", match_method="description", confidence=0.9,
              needs_review=False, flags=[])
    r = _score(tmp_path, outputs)
    m = r["additional_metrics"]
    assert r["match_precision"] == round(17 / 18, 4)
    assert r["match_recall"] == 1.0
    assert m["review_routing"]["fn"] == 1 and m["review_routing"]["unmatchable_lines_guessed"] == 1
    assert m["flags"]["needs_human_review"]["caught"] == 0


def test_not_carried_flag_missing_is_reported(tmp_path, outputs):
    _line(outputs["rfq_03_tricounty"], 8)["flags"] = ["needs_human_review"]
    m = _score(tmp_path, outputs)["additional_metrics"]
    assert m["flags"]["not_carried"]["recall"] == 0.0
    assert m["flags"]["needs_human_review"]["unexpected"] == 1


def test_quantity_and_unit_errors_lower_extraction(tmp_path, outputs):
    _line(outputs["rfq_03_tricounty"], 6)["unit"] = "PAIL"
    _line(outputs["rfq_01_email"], 4)["quantity"] = 200
    r = _score(tmp_path, outputs)
    assert r["extraction_accuracy"] == round(17 / 19, 4)
    assert r["additional_metrics"]["unit_accuracy"] == round(18 / 19, 4)
    assert r["additional_metrics"]["quantity_accuracy"] == round(18 / 19, 4)


def test_inserted_line_does_not_shift_every_later_line(tmp_path, outputs):
    """A delivery note extracted as a line renumbers the rest; alignment must still pair them."""
    doc = outputs["rfq_03_tricounty"]
    for ln in doc["lines"]:
        ln["line"] += 1
    doc["lines"].insert(0, {"line": 1, "as_written": "Deliver to Plant 2, 4100 County Rd 9. Dock closes 2pm.",
                            "quantity": None, "unit": None, "ridgeline_part_number": None, "match_method": None,
                            "confidence": None, "needs_review": True, "flags": ["needs_human_review"]})
    r = _score(tmp_path, outputs)
    m = r["additional_metrics"]
    assert r["extraction_accuracy"] == 1.0 and r["match_recall"] == 1.0
    assert m["line_alignment"] == {"missing_lines": 0, "spurious_lines": 1, "renumbered_lines": 8}
    assert m["per_rfq"]["rfq_03_tricounty"]["spurious_lines"] == 1


def test_missing_output_file_scores_zero_for_that_rfq(tmp_path, outputs):
    del outputs["rfq_02_clearwater"]
    r = _score(tmp_path, outputs)
    m = r["additional_metrics"]
    assert r["extraction_accuracy"] == round(13 / 19, 4)
    assert r["match_recall"] == round(11 / 17, 4)
    assert r["match_precision"] == 1.0
    assert m["line_alignment"]["missing_lines"] == 6
    assert any("output file missing" in e["issues"] for e in m["errors"])


def test_wrong_customer_is_reported(tmp_path, outputs):
    outputs["rfq_01_email"]["customer_id"] = "C9999"
    m = _score(tmp_path, outputs)["additional_metrics"]
    assert m["customer_id_accuracy"] == round(2 / 3, 4)
    assert not m["per_rfq"]["rfq_01_email"]["customer_ok"]


def test_threshold_sweep_reconstructs_the_gate():
    ok = {"ridgeline_part_number": "RL1", "confidence": 0.8, "needs_review": False, "flags": []}
    low = {"ridgeline_part_number": "RL1", "confidence": 0.6, "needs_review": True, "flags": ["low_confidence"]}
    held = {"ridgeline_part_number": "RL1", "confidence": 0.9, "needs_review": True, "flags": ["pre_review_failed"]}
    assert auto_accepted(ok, 0.7, 0.7) and not auto_accepted(ok, 0.85, 0.7)
    assert auto_accepted(low, 0.5, 0.7) and not auto_accepted(low, 0.7, 0.7)
    assert not auto_accepted(held, 0.5, 0.7)


def test_sweep_includes_pipeline_threshold_and_is_monotonic(tmp_path, outputs):
    sweep = _score(tmp_path, outputs)["additional_metrics"]["threshold_sweep"]
    assert THRESHOLD in [row["threshold"] for row in sweep]
    rates = [row["auto_accept_rate"] for row in sweep]
    assert rates == sorted(rates, reverse=True)


def test_alignment_pairs_part_number_with_appended_description():
    key = [{"line": 1, "as_written": "APX-BB-6206ZZ"}]
    out = [{"line": 1, "as_written": "APX-BB-6206ZZ Ball bearing 6206 ZZ shielded"}]
    al = align(key, out)
    assert len(al.pairs) == 1 and not al.missing and not al.spurious


def test_report_renders(tmp_path, outputs):
    text = render_report(_score(tmp_path, outputs))
    assert "# Evaluation report" in text and "(current)" in text


def test_cli_fail_under_gate(tmp_path, outputs):
    _line(outputs["rfq_02_clearwater"], 4)["ridgeline_part_number"] = "RL000001"
    _score(tmp_path, outputs)
    args = ["--config", str(REPO / "config.yaml"), "evaluate", "--outputs", str(tmp_path / "outputs"),
            "-o", str(tmp_path / "results.json"), "--report", str(tmp_path / "report.md")]
    assert main(args) == 0
    assert main(args + ["--fail-under", "0.9"]) == 1  # wrong part auto-accepted trips the gate
    assert json.loads((tmp_path / "results.json").read_text())["match_recall"] == round(16 / 17, 4)
