"""Entrypoint 7: build the quote for lines that passed pre-review.

Pricing is deterministic (catalog list price x pricing-tier multiplier); the LLM
only writes the prose fields, which are rendered into the fixed template
templates/quote.md.
"""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta

from ..prompts import load_prompt
from ..schemas import Quote, QuoteLine, RFQContext
from ..services import Services
from ..templates import load_template

log = logging.getLogger(__name__)

SCHEMA = {
    "type": "object",
    "properties": {
        "greeting": {"type": "string"},
        "line_notes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"line": {"type": "integer"}, "note": {"type": "string"}},
                "required": ["line", "note"],
            },
        },
        "pending_summary": {"type": "string"},
        "closing": {"type": "string"},
    },
    "required": ["greeting", "line_notes", "pending_summary", "closing"],
}


def _money(value: float) -> str:
    return f"${value:,.2f}"


def quotable(ctx: RFQContext):
    return [
        ln for ln in ctx.lines
        if ln.matched and ln.product is not None and ln.pre_review == "pass" and not ln.needs_review
        and ln.quantity is not None
    ]


def run(ctx: RFQContext, services: Services, *, today: date | None = None) -> RFQContext:
    lines = quotable(ctx)
    if not lines:
        log.info("[%s] no line passed pre-review; quote not built", ctx.rfq_id)
        ctx.quote = None
        return ctx

    pricing = services.settings.pricing
    tier = ctx.customer.pricing_tier if ctx.customer else "standard"
    multiplier = float(pricing["tier_multipliers"].get(tier, 1.0))
    quote_lines = []
    for ln in lines:
        unit_price = round(ln.product.list_price * multiplier, 2)
        quote_lines.append(QuoteLine(
            line=ln.line, part_number=ln.product.part_number, description=ln.product.description,
            quantity=ln.quantity, unit=ln.product.unit, unit_price=unit_price,
            extended_price=round(unit_price * ln.quantity, 2),
        ))
    excluded = [ln for ln in ctx.lines if ln not in lines]
    subtotal = round(sum(q.extended_price for q in quote_lines), 2)

    facts = {
        "customer": ctx.customer.name if ctx.customer else (ctx.rfq.customer_name if ctx.rfq else None),
        "contact_name": ctx.rfq.contact_name if ctx.rfq else None,
        "quoted_lines": [
            {"line": q.line, "requested": ln.as_written, "part_number": q.part_number, "description": q.description,
             "quantity": q.quantity, "unit": q.unit, "matcher_notes": ln.notes, "flags": ln.flags}
            for q, ln in zip(quote_lines, lines)
        ],
        "not_quoted": [{"line": ln.line, "requested": ln.as_written, "why": ln.notes or ln.flags} for ln in excluded],
        "valid_days": pricing["quote_valid_days"],
    }
    text_fields = services.llm.complete_json(
        model=services.settings.model_for("build_quote"),
        system=load_prompt("build_quote"),
        prompt="Quote facts:\n" + json.dumps(facts, indent=2),
        schema=SCHEMA,
    )
    notes_by_line = {int(n["line"]): n["note"].strip() for n in text_fields.get("line_notes", []) if n.get("note")}
    for q in quote_lines:
        q.note = notes_by_line.get(q.line)

    today = today or date.today()
    rows = "\n".join(
        f"| {q.line} | {q.part_number} | {q.description} | {q.quantity:g} | {q.unit} | {_money(q.unit_price)} | {_money(q.extended_price)} |"
        for q in quote_lines
    )
    notes_md = "\n".join(f"- Line {q.line}: {q.note}" for q in quote_lines if q.note)
    pending = (text_fields.get("pending_summary") or "").strip()
    text = load_template("quote.md").substitute(
        rfq_id=ctx.rfq_id,
        customer_name=facts["customer"] or "Unknown customer",
        customer_id=ctx.customer.customer_id if ctx.customer else "n/a",
        pricing_tier=tier,
        date=today.isoformat(),
        valid_until=(today + timedelta(days=int(pricing["quote_valid_days"]))).isoformat(),
        greeting=text_fields.get("greeting", "").strip(),
        line_rows=rows,
        subtotal=_money(subtotal),
        line_notes=("## Notes\n\n" + notes_md) if notes_md else "",
        pending_section=("## Items pending clarification\n\n" + pending) if pending else "",
        closing=text_fields.get("closing", "").strip(),
    )
    ctx.quote = Quote(
        rfq_id=ctx.rfq_id,
        customer_id=ctx.customer.customer_id if ctx.customer else None,
        customer_name=facts["customer"],
        lines=quote_lines,
        excluded_lines=[ln.line for ln in excluded],
        subtotal=subtotal,
        text=text,
    )
    log.info("[%s] quote built: %d line(s), subtotal %s", ctx.rfq_id, len(quote_lines), _money(subtotal))
    return ctx
