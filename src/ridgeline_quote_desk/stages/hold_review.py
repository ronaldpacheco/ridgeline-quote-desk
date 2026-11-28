"""Entrypoint 8: persist the result for the quote desk.

outputs/<rfq_id>.json          line-level result in the agreed output format
outputs/quotes/<rfq_id>.md     draft quote (when one was built)
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from ..schemas import OutputDocument, OutputLine, RFQContext
from ..services import Services

log = logging.getLogger(__name__)


def _output_unit(ln) -> str | None:
    """Report the Ridgeline selling unit once the match is accepted (or the customer gave no unit);
    otherwise keep the customer's unit so an unconfirmed conversion is never presented as fact."""
    if ln.product is None:
        return ln.unit
    if ln.unit is None or ln.unit.upper() == ln.product.unit or ln.pre_review == "pass":
        return ln.product.unit
    return ln.unit


def _stub_line(ctx: RFQContext) -> OutputLine:
    reasons = "; ".join(i.message for i in ctx.issues) or "Request could not be processed."
    source = Path(ctx.raw.source).name if ctx.raw else ctx.rfq_id
    return OutputLine(
        line=1, as_written=f"(entire request: {source})", quantity=None, unit=None, ridgeline_part_number=None,
        match_method=None, confidence=None, needs_review=True, flags=["stub"],
        note=f"Not processed automatically; handle the whole request manually. Reason: {reasons}",
    )


def build_output(ctx: RFQContext) -> OutputDocument:
    lines: list[OutputLine] = []
    for ln in ctx.lines:
        flags = list(ln.flags)
        needs_review = ln.needs_review
        if ctx.status == "manual_only":
            needs_review = True
            flags.append("manual_handling")
        lines.append(OutputLine(
            line=ln.line,
            as_written=ln.as_written,
            quantity=ln.quantity,
            unit=_output_unit(ln),
            ridgeline_part_number=ln.ridgeline_part_number,
            match_method=ln.match_method,
            confidence=ln.confidence if ln.matched else None,
            needs_review=needs_review,
            flags=flags,
            note=" ".join(ln.notes) or None,
        ))
    if not lines:
        lines = [_stub_line(ctx)]
    customer_name = ctx.customer.name if ctx.customer else (ctx.rfq.customer_name if ctx.rfq else None)
    return OutputDocument(
        rfq_id=ctx.rfq_id,
        customer_id=ctx.customer.customer_id if ctx.customer else None,
        customer_name=customer_name,
        lines=lines,
        non_item_rows=ctx.rfq.non_item_rows if ctx.rfq else [],
    )


def run(ctx: RFQContext, services: Services) -> Path:
    out_dir = services.settings.path(services.settings.output["path"])
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{ctx.rfq_id}.json"
    target.write_text(json.dumps(build_output(ctx).model_dump(mode="json"), indent=2) + "\n")

    quote_path = services.settings.path(services.settings.output["quotes_path"]) / f"{ctx.rfq_id}.md"
    if ctx.quote is not None:
        quote_path.parent.mkdir(parents=True, exist_ok=True)
        quote_path.write_text(ctx.quote.text)
    elif quote_path.exists():
        quote_path.unlink()  # stale draft from a previous run
    if not ctx.halted:
        ctx.status = "complete"
    log.info("[%s] held for review at %s (status=%s)", ctx.rfq_id, target, ctx.status)
    return target
