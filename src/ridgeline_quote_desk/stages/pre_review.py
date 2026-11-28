"""Entrypoint 6: LLM quality gate. Checks every matched part against the raw RFQ text (pass/fail + reason).

Failures are flagged on the line and raised for human review with the reason.
"""

from __future__ import annotations

import json
import logging

from ..prompts import load_prompt
from ..schemas import ReviewIssue, RFQContext
from ..services import Services

log = logging.getLogger(__name__)
STAGE = "pre_review"

SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "line": {"type": "integer"},
                    "verdict": {"type": "string", "enum": ["pass", "fail"]},
                    "reason": {"type": "string"},
                },
                "required": ["line", "verdict", "reason"],
            },
        }
    },
    "required": ["items"],
}


def run(ctx: RFQContext, services: Services) -> RFQContext:
    lines = [ln for ln in ctx.lines if ln.matched and ln.product is not None]
    if not lines:
        return ctx
    payload = [
        {
            "line": ln.line,
            "as_written": ln.as_written,
            "normalized_description": ln.description,
            "quantity": ln.quantity,
            "customer_unit": ln.unit,
            "matched_part_number": ln.ridgeline_part_number,
            "matched_product": ln.product.description,
            "product_category": ln.product.category,
            "sold_per": ln.product.unit,
            "match_method": ln.match_method,
            "matcher_notes": ln.notes,
        }
        for ln in lines
    ]
    raw_text = ctx.raw.text if ctx.raw else ""
    result = services.llm.complete_json(
        model=services.settings.model_for("pre_review"),
        system=load_prompt("pre_review"),
        prompt=f"<rfq>\n{raw_text}\n</rfq>\n\nMatched lines to check:\n{json.dumps(payload, indent=2)}",
        schema=SCHEMA,
    )
    verdicts = {int(v["line"]): v for v in result.get("items", [])}

    issues: list[ReviewIssue] = []
    for ln in lines:
        v = verdicts.get(ln.line)
        if v is None:
            ln.pre_review = "fail"
            reason = "Pre-review returned no verdict for this line."
        else:
            ln.pre_review = v["verdict"]
            reason = (v.get("reason") or "").strip() or "Pre-review failed."
        if ln.pre_review == "fail":
            ln.add_flag("pre_review_failed", reason)
            issues.append(ReviewIssue(stage=STAGE, code="pre_review_failed", message=reason, line=ln.line))

    if issues:
        location = services.review.submit(ctx, STAGE, issues, resubmittable=ctx.status != "manual_only")
        ctx.review_packets.append(location)
        ctx.issues.extend(issues)
        log.warning("[%s] pre-review failed %d/%d line(s) -> %s", ctx.rfq_id, len(issues), len(lines), location)
    else:
        log.info("[%s] pre-review passed %d line(s)", ctx.rfq_id, len(lines))
    return ctx
