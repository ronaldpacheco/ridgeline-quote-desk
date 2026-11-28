"""Score pipeline outputs (outputs/<rfq_id>.json) against the answer key (data/answer_key/<rfq_id>.json).

Headline metrics (the ones in evaluation/results.json):

- extraction_accuracy  answer-key lines whose quantity AND unit were extracted correctly.
                       A key line the pipeline never produced counts as wrong.
- match_precision      of every Ridgeline part number the pipeline put on a line (reviewed or
                       not), the share that is the expected one. A part number guessed for an
                       item that should have stayed unmatched, or for an invented line, is a
                       false positive.
- match_recall         of the key lines that have an expected part number, the share where the
                       pipeline produced exactly that part number.

additional_metrics adds review routing (needs_review treated as a classifier of "a human must
look at this line"), the safety metric that matters most (wrong parts that were auto-accepted),
flag recall, method accuracy, confidence calibration, a sweep of the needs_review confidence
threshold, per-RFQ detail and every line-level error.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .alignment import align

# Flags that state the outcome of a line, so the pipeline must agree with the key on them.
# Anything else it emits (low_confidence, close_substitute, pre_review_failed, ...) is
# informational and is not counted as a false positive.
OUTCOME_FLAGS = ("discontinued_replaced", "not_carried", "needs_human_review")
# Key flags that mean the line must reach a human instead of being auto-quoted.
REVIEW_FLAGS = {"needs_human_review", "not_carried"}
# Flags that do not by themselves force review (used to separate "low confidence" from other reasons).
NON_REVIEW_FLAGS = {"low_confidence", "discontinued_replaced"}
SWEEP = [round(0.5 + 0.05 * i, 2) for i in range(11)]  # 0.50 .. 1.00


def _ratio(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def _num(value: float | None) -> float:
    """Headline metrics must be numbers in [0, 1]; an empty denominator scores 0."""
    return 0.0 if value is None else value


def _same_qty(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) < 1e-9


def _unit(u: str | None) -> str:
    return (u or "").strip().upper()


def should_review(key_line: dict[str, Any]) -> bool:
    return key_line.get("expected_part_number") is None or bool(REVIEW_FLAGS & set(key_line.get("flags", [])))


def auto_accepted(out_line: dict[str, Any], threshold: float, pipeline_threshold: float) -> bool:
    """Would this line skip human review if the confidence gate were set to `threshold`?

    The output only records the final needs_review, so the reason is reconstructed: a line with
    confidence at or above the pipeline's own threshold that still needs review was held for
    another reason (pre-review failure, ambiguity, ...). Below it, low_confidence is assumed to be
    the only reason unless another review flag is present.
    """
    pn, conf = out_line.get("ridgeline_part_number"), out_line.get("confidence")
    if not pn or conf is None:
        return False
    flags = set(out_line.get("flags", []))
    held_for_other_reason = bool(out_line.get("needs_review")) and (
        conf >= pipeline_threshold or bool(flags - NON_REVIEW_FLAGS)
    )
    return conf >= threshold and not held_for_other_reason


@dataclass
class _Tally:
    lines: int = 0
    extraction_ok: int = 0
    quantity_ok: int = 0
    unit_ok: int = 0
    predicted: int = 0
    predicted_ok: int = 0
    expected: int = 0
    expected_ok: int = 0
    decision_ok: int = 0
    method_total: int = 0
    method_ok: int = 0
    review: dict[str, int] = field(default_factory=lambda: {"tp": 0, "fp": 0, "fn": 0, "tn": 0})
    unmatchable: int = 0
    unmatchable_guessed: int = 0
    wrong_auto_accepted: int = 0
    auto_accepted: int = 0
    auto_accepted_ok: int = 0
    missing: int = 0
    spurious: int = 0
    renumbered: int = 0
    flag_expected: dict[str, int] = field(default_factory=dict)
    flag_caught: dict[str, int] = field(default_factory=dict)
    flag_unexpected: dict[str, int] = field(default_factory=dict)
    scored: list[tuple[float, bool]] = field(default_factory=list)  # (confidence, part correct)
    sweep_lines: list[tuple[dict[str, Any], str | None]] = field(default_factory=list)  # (out line, expected pn)
    errors: list[dict[str, Any]] = field(default_factory=list)


def _score_pair(t: _Tally, rfq_id: str, k: dict[str, Any] | None, o: dict[str, Any] | None,
                sim: float | None, pipeline_threshold: float) -> dict[str, bool]:
    """Score one key line against its output line (either side may be absent)."""
    o = o or {}
    exp_pn = k.get("expected_part_number") if k else None
    got_pn = o.get("ridgeline_part_number")
    needs_review = bool(o.get("needs_review")) if o else True  # a dropped line is not auto-quoted
    issues: list[str] = []
    res = {"extraction_ok": False, "match_ok": False}

    if got_pn:
        t.predicted += 1
        t.predicted_ok += got_pn == exp_pn
    if o and got_pn and o.get("confidence") is not None:
        t.scored.append((float(o["confidence"]), got_pn == exp_pn))
    if o:
        t.sweep_lines.append((o, exp_pn))
    if o and got_pn and not needs_review:
        t.auto_accepted += 1
        if got_pn == exp_pn:
            t.auto_accepted_ok += 1
        else:
            t.wrong_auto_accepted += 1
            issues.append(f"wrong part {got_pn} auto-accepted (expected {exp_pn})")

    if k is None:  # spurious output line
        t.spurious += 1
        issues.insert(0, "output line has no answer-key line (invented or non-item row)")
        t.errors.append({"rfq_id": rfq_id, "line": o.get("line"), "as_written": o.get("as_written"), "issues": issues})
        return res

    t.lines += 1
    qty_ok = bool(o) and _same_qty(o.get("quantity"), k["quantity"])
    unit_ok = bool(o) and _unit(o.get("unit")) == _unit(k.get("unit"))
    t.quantity_ok += qty_ok
    t.unit_ok += unit_ok
    if qty_ok and unit_ok:
        t.extraction_ok += 1
        res["extraction_ok"] = True
    if not o:
        t.missing += 1
        issues.append("line missing from output")
    else:
        if not qty_ok:
            issues.append(f"quantity {o.get('quantity')} != {k['quantity']}")
        if not unit_ok:
            issues.append(f"unit {o.get('unit')} != {k.get('unit')}")
        if o.get("line") != k["line"]:
            t.renumbered += 1

    if exp_pn:
        t.expected += 1
        t.expected_ok += got_pn == exp_pn
    if got_pn == exp_pn:
        t.decision_ok += 1
        res["match_ok"] = True
    elif not (got_pn and not needs_review):  # wrong auto-accept already reported
        issues.append(f"part {got_pn} != expected {exp_pn}")
    if exp_pn is None:
        t.unmatchable += 1
        if got_pn:
            t.unmatchable_guessed += 1

    if k.get("match_method"):
        t.method_total += 1
        if o.get("match_method") == k["match_method"]:
            t.method_ok += 1
        elif o:
            issues.append(f"match_method {o.get('match_method')} != {k['match_method']}")

    must_review = should_review(k)
    cell = ("tp" if needs_review else "fn") if must_review else ("fp" if needs_review else "tn")
    t.review[cell] += 1
    if cell == "fn":
        issues.append("needed human review but was auto-accepted")

    exp_flags = set(k.get("flags", [])) & set(OUTCOME_FLAGS)
    got_flags = set(o.get("flags", [])) & set(OUTCOME_FLAGS)
    for f in exp_flags:
        t.flag_expected[f] = t.flag_expected.get(f, 0) + 1
        if f in got_flags:
            t.flag_caught[f] = t.flag_caught.get(f, 0) + 1
        else:
            issues.append(f"missing flag {f}")
    for f in got_flags - exp_flags:
        t.flag_unexpected[f] = t.flag_unexpected.get(f, 0) + 1

    if issues:
        t.errors.append({"rfq_id": rfq_id, "line": k["line"], "as_written": k.get("as_written"),
                         "similarity": sim, "issues": issues})
    return res


def _sweep(t: _Tally, pipeline_threshold: float) -> list[dict[str, Any]]:
    rows = []
    n = len(t.sweep_lines)
    for thr in sorted(set(SWEEP + [pipeline_threshold])):
        accepted = [(o, exp) for o, exp in t.sweep_lines if auto_accepted(o, thr, pipeline_threshold)]
        ok = sum(o["ridgeline_part_number"] == exp for o, exp in accepted)
        rows.append({
            "threshold": thr,
            "auto_accept_rate": _ratio(len(accepted), n),
            "auto_accept_precision": _ratio(ok, len(accepted)),
            "wrong_parts_auto_accepted": len(accepted) - ok,
            "review_rate": _ratio(n - len(accepted), n),
        })
    return rows


def _calibration(scored: list[tuple[float, bool]]) -> dict[str, Any]:
    if not scored:
        return {"matched_lines_with_confidence": 0, "brier_score": None,
                "mean_confidence_correct": None, "mean_confidence_incorrect": None}
    correct = [c for c, ok in scored if ok]
    wrong = [c for c, ok in scored if not ok]
    return {
        "matched_lines_with_confidence": len(scored),
        "brier_score": round(sum((c - ok) ** 2 for c, ok in scored) / len(scored), 4),
        "mean_confidence_correct": round(sum(correct) / len(correct), 4) if correct else None,
        "mean_confidence_incorrect": round(sum(wrong) / len(wrong), 4) if wrong else None,
    }


def _unkeyed_summary(path: Path) -> dict[str, Any]:
    lines = json.loads(path.read_text()).get("lines", [])
    n = len(lines)
    return {
        "lines": n,
        "matched_rate": _ratio(sum(bool(ln.get("ridgeline_part_number")) for ln in lines), n),
        "review_rate": _ratio(sum(bool(ln.get("needs_review")) for ln in lines), n),
    }


def evaluate(outputs_dir: Path, answer_dir: Path, threshold: float) -> dict[str, Any]:
    """Score every answer-key file against its output. `threshold` is the pipeline's needs_review gate."""
    t = _Tally()
    per_rfq: dict[str, Any] = {}
    customers_ok = 0
    keyed: set[str] = set()

    for key_file in sorted(answer_dir.glob("*.json")):
        key = json.loads(key_file.read_text())
        rfq_id = key.get("rfq_id", key_file.stem)
        keyed.add(key_file.name)
        out_file = outputs_dir / key_file.name
        out = json.loads(out_file.read_text()) if out_file.exists() else None
        if out is None:
            t.errors.append({"rfq_id": rfq_id, "line": None, "as_written": None, "issues": ["output file missing"]})
            out = {"customer_id": None, "lines": []}

        al = align(key["lines"], out.get("lines", []))
        stats = {"lines": len(key["lines"]), "extraction_ok": 0, "match_ok": 0,
                 "customer_ok": out.get("customer_id") == key.get("customer_id"),
                 "missing_lines": len(al.missing), "spurious_lines": len(al.spurious),
                 "needs_review": sum(bool(o.get("needs_review")) for o in out.get("lines", []))}
        customers_ok += stats["customer_ok"]
        if not stats["customer_ok"]:
            t.errors.append({"rfq_id": rfq_id, "line": None, "as_written": None,
                             "issues": [f"customer_id {out.get('customer_id')} != {key.get('customer_id')}"]})
        for k, o, sim in al.pairs:
            r = _score_pair(t, rfq_id, k, o, sim, threshold)
            stats["extraction_ok"] += r["extraction_ok"]
            stats["match_ok"] += r["match_ok"]
        for k in al.missing:
            _score_pair(t, rfq_id, k, None, None, threshold)
        for o in al.spurious:
            _score_pair(t, rfq_id, None, o, None, threshold)
        per_rfq[rfq_id] = stats

    precision = _ratio(t.predicted_ok, t.predicted)
    recall = _ratio(t.expected_ok, t.expected)
    f1 = (round(2 * precision * recall / (precision + recall), 4)
          if precision is not None and recall is not None and precision + recall else None)
    rv = t.review
    rv_p, rv_r = _ratio(rv["tp"], rv["tp"] + rv["fp"]), _ratio(rv["tp"], rv["tp"] + rv["fn"])
    flags = {
        f: {"expected": t.flag_expected.get(f, 0), "caught": t.flag_caught.get(f, 0),
            "recall": _ratio(t.flag_caught.get(f, 0), t.flag_expected.get(f, 0)),
            "unexpected": t.flag_unexpected.get(f, 0)}
        for f in OUTCOME_FLAGS
    }

    return {
        "threshold": threshold,
        "extraction_accuracy": _num(_ratio(t.extraction_ok, t.lines)),
        "match_precision": _num(precision),
        "match_recall": _num(recall),
        "additional_metrics": {
            "counts": {
                "rfqs_scored": len(per_rfq),
                "answer_key_lines": t.lines,
                "expected_part_numbers": t.expected,
                "predicted_part_numbers": t.predicted,
                "correct_part_numbers": t.expected_ok,
                "lines_that_must_be_reviewed": rv["tp"] + rv["fn"],
            },
            "match_f1": f1,
            "quantity_accuracy": _ratio(t.quantity_ok, t.lines),
            "unit_accuracy": _ratio(t.unit_ok, t.lines),
            "line_decision_accuracy": _ratio(t.decision_ok, t.lines),
            "match_method_accuracy": _ratio(t.method_ok, t.method_total),
            "customer_id_accuracy": _ratio(customers_ok, len(per_rfq)),
            "line_alignment": {"missing_lines": t.missing, "spurious_lines": t.spurious,
                               "renumbered_lines": t.renumbered},
            "review_routing": {
                **rv,
                "precision": rv_p,
                "recall": rv_r,
                "false_alarm_rate": _ratio(rv["fp"], rv["fp"] + rv["tn"]),
                "unmatchable_lines": t.unmatchable,
                "unmatchable_lines_guessed": t.unmatchable_guessed,
            },
            "auto_accept": {
                "lines": t.auto_accepted,
                "rate": _ratio(t.auto_accepted, t.lines + t.spurious),
                "precision": _ratio(t.auto_accepted_ok, t.auto_accepted),
                "wrong_parts_auto_accepted": t.wrong_auto_accepted,
            },
            "flags": flags,
            "confidence_calibration": _calibration(t.scored),
            "threshold_sweep": _sweep(t, threshold),
            "per_rfq": per_rfq,
            "unkeyed_outputs": {
                p.stem: _unkeyed_summary(p)
                for p in sorted(outputs_dir.glob("*.json")) if p.name not in keyed
            },
            "errors": t.errors,
        },
    }
