"""Entrypoint 2: LLM normalization of raw RFQ text into the ExtractedRFQ schema (output: dict)."""

from __future__ import annotations

import logging

from ..prompts import load_prompt
from ..schemas import ExtractedRFQ, RFQContext, llm_json_schema
from ..services import Services

log = logging.getLogger(__name__)


def run(ctx: RFQContext, services: Services) -> RFQContext:
    if ctx.raw is None or not ctx.raw.text.strip():
        log.warning("[%s] nothing to extract (empty raw text)", ctx.rfq_id)
        ctx.extracted = None
        return ctx
    prompt = (
        f"RFQ id: {ctx.rfq_id}\nSource format: {ctx.raw.content_type}\n\n"
        f"<rfq>\n{ctx.raw.text}\n</rfq>"
    )
    ctx.extracted = services.llm.complete_json(
        model=services.settings.model_for("extract"),
        system=load_prompt("extract"),
        prompt=prompt,
        schema=llm_json_schema(ExtractedRFQ),
    )
    log.info("[%s] extracted %d line(s)", ctx.rfq_id, len(ctx.extracted.get("lines") or []))
    return ctx
