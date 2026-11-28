"""Entrypoint 3: pydantic validation of the extracted dict + critical-value checks.

Blocking issues (nothing readable, schema invalid, no items) halt the RFQ and
raise it for human review. Line-level issues (missing quantity, ambiguous item)
are raised for review too, but only mark those lines; the rest keeps flowing.

Every validation that finds issues counts as one flag in the review ledger.
A human-corrected packet can be sent back (`resubmission=True`) only while the
file has fewer than `review.max_flags` flags; at the limit it goes to
review/manual/ and must be handled manually end to end.
"""

from __future__ import annotations

import logging

from pydantic import ValidationError

from ..adapters.review import ManualOnlyError
from ..schemas import ExtractedRFQ, LineResult, ReviewIssue, RFQContext
from ..services import Services

log = logging.getLogger(__name__)
STAGE = "validate"


def _issue(code: str, message: str, *, line: int | None = None, blocking: bool = False) -> ReviewIssue:
    return ReviewIssue(stage=STAGE, code=code, message=message, line=line, blocking=blocking)


def check_line(line: LineResult) -> list[ReviewIssue]:
    issues = []
    if not (line.part_number or (line.description and line.description.strip())):
        line.skip_matching = True
        issues.append(_issue("missing_item", "No part number or description to identify the item.", line=line.line))
    if line.quantity is None or line.quantity <= 0:
        issues.append(_issue("missing_quantity", "Quantity is missing or not a positive number.", line=line.line))
    if line.ambiguity:
        issues.append(_issue("ambiguous_item", line.ambiguity, line=line.line))
    for issue in issues:
        line.add_flag("needs_human_review", issue.message)
    return issues


def run(ctx: RFQContext, services: Services, *, resubmission: bool = False) -> RFQContext:
    settings = services.settings
    review = services.review
    max_flags = int(settings.review["max_flags"])

    if resubmission:
        count = review.flag_count(ctx.rfq_id)
        if count >= max_flags:
            ctx.status = "manual_only"
            raise ManualOnlyError(
                f"{ctx.rfq_id} has been flagged {count} time(s) (limit {max_flags}); it cannot be sent back "
                "and must be handled manually."
            )

    ctx.issues = [i for i in ctx.issues if i.stage != STAGE]
    ctx.status = "in_progress"
    ctx.lines = []
    issues: list[ReviewIssue] = []
    rfq: ExtractedRFQ | None = None

    if ctx.extracted is None:
        reason = (ctx.raw.metadata.get("load_error") if ctx.raw else None) or "empty document"
        issues.append(_issue("no_content", f"No text could be read from the request ({reason}).", blocking=True))
    else:
        try:
            rfq = ExtractedRFQ.model_validate(ctx.extracted)
        except ValidationError as exc:
            issues.append(_issue("schema_invalid", f"Extraction does not match the schema: {exc.errors()[:5]}", blocking=True))

    if rfq is not None:
        if not rfq.lines:
            issues.append(_issue("no_lines", "No requested items were found.", blocking=True))
        for i, item in enumerate(rfq.lines, 1):
            item.line = i  # enforce the 1..n sequence

        if not (rfq.customer_name or rfq.contact_email):
            issues.append(_issue("missing_customer", "The requesting customer could not be identified."))
        else:
            customer, score = services.data.find_customer(rfq.customer_name, rfq.contact_email)
            if customer and score >= float(settings.search["customer_match_min_score"]):
                ctx.customer = customer
            else:
                issues.append(
                    _issue("unknown_customer", f"'{rfq.customer_name}' does not match a known customer account.")
                )

        ctx.rfq = rfq
        ctx.lines = [LineResult.from_extracted(item) for item in rfq.lines]
        for line in ctx.lines:
            issues.extend(check_line(line))

    if issues:
        ctx.flag_count = review.increment_flags(ctx.rfq_id)
        resubmittable = ctx.flag_count < max_flags
        ctx.issues.extend(issues)
        if not resubmittable:
            ctx.status = "manual_only"
        elif any(i.blocking for i in issues):
            ctx.status = "held_for_review"
        location = review.submit(ctx, STAGE, issues, resubmittable=resubmittable)
        ctx.review_packets.append(location)
        log.warning(
            "[%s] %d validation issue(s), flag %d/%d -> %s",
            ctx.rfq_id, len(issues), ctx.flag_count, max_flags, location,
        )
    else:
        log.info("[%s] validation passed (%d lines, customer %s)", ctx.rfq_id, len(ctx.lines),
                 ctx.customer.customer_id if ctx.customer else None)
    return ctx
