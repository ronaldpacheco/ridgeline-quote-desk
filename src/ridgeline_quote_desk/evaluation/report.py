"""Render evaluation results as a short Markdown report (evaluation/report.md)."""

from __future__ import annotations

from typing import Any


def _fmt(v: Any) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v:.3f}".rstrip("0").rstrip(".") if v not in (0.0, 1.0) else f"{v:.1f}"
    return str(v)


def render_report(results: dict[str, Any]) -> str:
    m = results["additional_metrics"]
    rv, aa, cal = m["review_routing"], m["auto_accept"], m["confidence_calibration"]
    out = [
        "# Evaluation report",
        "",
        f"Scored {m['counts']['rfqs_scored']} RFQs / {m['counts']['answer_key_lines']} answer-key lines. "
        f"needs_review confidence threshold: **{results['threshold']}**.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Extraction accuracy (quantity + unit) | {_fmt(results['extraction_accuracy'])} |",
        f"| Match precision | {_fmt(results['match_precision'])} |",
        f"| Match recall | {_fmt(results['match_recall'])} |",
        f"| Match F1 | {_fmt(m['match_f1'])} |",
        f"| Line decision accuracy (part or correctly none) | {_fmt(m['line_decision_accuracy'])} |",
        f"| Match method accuracy | {_fmt(m['match_method_accuracy'])} |",
        f"| Customer ID accuracy | {_fmt(m['customer_id_accuracy'])} |",
        f"| Review routing precision / recall | {_fmt(rv['precision'])} / {_fmt(rv['recall'])} |",
        f"| Review false-alarm rate | {_fmt(rv['false_alarm_rate'])} |",
        f"| Unmatchable lines guessed | {rv['unmatchable_lines_guessed']} of {rv['unmatchable_lines']} |",
        f"| Auto-accept rate / precision | {_fmt(aa['rate'])} / {_fmt(aa['precision'])} |",
        f"| **Wrong parts auto-accepted** | **{aa['wrong_parts_auto_accepted']}** |",
        f"| Brier score (matched lines) | {_fmt(cal['brier_score'])} |",
        "",
        "## Per RFQ",
        "",
        "| RFQ | Lines | Extraction OK | Match OK | Customer | Missing | Spurious | Needs review |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for rfq, s in m["per_rfq"].items():
        out.append(f"| {rfq} | {s['lines']} | {s['extraction_ok']} | {s['match_ok']} | "
                   f"{'ok' if s['customer_ok'] else 'wrong'} | {s['missing_lines']} | {s['spurious_lines']} | {s['needs_review']} |")

    out += ["", "## Outcome flags", "", "| Flag | Expected | Caught | Unexpected |", "|---|---|---|---|"]
    for f, s in m["flags"].items():
        out.append(f"| {f} | {s['expected']} | {s['caught']} | {s['unexpected']} |")

    out += ["", "## Threshold sweep", "",
            "What-if for `review.confidence_threshold`, reconstructed from the recorded confidences. "
            "Lines held for other reasons (pre-review failure, ambiguity, not carried) stay held at every threshold.",
            "", "| Threshold | Auto-accept rate | Auto-accept precision | Wrong auto-accepted | Review rate |",
            "|---|---|---|---|---|"]
    for row in m["threshold_sweep"]:
        mark = " (current)" if row["threshold"] == results["threshold"] else ""
        out.append(f"| {row['threshold']}{mark} | {_fmt(row['auto_accept_rate'])} | {_fmt(row['auto_accept_precision'])} | "
                   f"{row['wrong_parts_auto_accepted']} | {_fmt(row['review_rate'])} |")

    out += ["", "## Errors", ""]
    if not m["errors"]:
        out.append("None.")
    for e in m["errors"]:
        where = f"{e['rfq_id']} line {e['line']}" if e.get("line") is not None else e["rfq_id"]
        out.append(f"- **{where}** `{e.get('as_written') or ''}`: " + "; ".join(e["issues"]))

    if m["unkeyed_outputs"]:
        out += ["", "## Outputs without an answer key", "",
                "Not scored; shown so reviewers can spot-check them.", "",
                "| RFQ | Lines | Matched | Needs review |", "|---|---|---|---|"]
        for rfq, s in m["unkeyed_outputs"].items():
            out.append(f"| {rfq} | {s['lines']} | {_fmt(s['matched_rate'])} | {_fmt(s['review_rate'])} |")
    return "\n".join(out) + "\n"
