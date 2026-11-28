"""Entrypoint 5: fallback matching by description (runs only for lines search.py did not resolve).

Retrieval: hybrid search (dense vectors + BM25, fused with RRF) over the product
index, reranked by a cross-encoder. Generation: one LLM call per RFQ picks the
right part from each line's reranked shortlist, or says it is ambiguous / not carried.
The chosen part number is then mapped to products exactly like search.py does.
"""

from __future__ import annotations

import json
import logging

from ..prompts import load_prompt
from ..schemas import LineResult, RFQContext
from ..services import Services
from .common import apply_product

log = logging.getLogger(__name__)

SETTLED_FLAGS = {"ambiguous_cross_reference"}

SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "line": {"type": "integer"},
                    "decision": {"type": "string", "enum": ["match", "ambiguous", "not_carried"]},
                    "part_number": {"type": ["string", "null"]},
                    "alternatives": {"type": "array", "items": {"type": "string"}},
                    "confidence": {"type": "number"},
                    "reason": {"type": "string"},
                },
                "required": ["line", "decision", "part_number", "alternatives", "confidence", "reason"],
            },
        }
    },
    "required": ["items"],
}


def pending_lines(ctx: RFQContext) -> list[LineResult]:
    return [
        ln for ln in ctx.lines
        if not ln.matched and not ln.skip_matching and not (SETTLED_FLAGS & set(ln.flags))
    ]


def query_for(line: LineResult) -> str:
    return (line.description or line.as_written).strip()


def run(ctx: RFQContext, services: Services) -> RFQContext:
    lines = pending_lines(ctx)
    if not lines:
        return ctx
    top_k = int(services.settings.search["rerank_top_k"])
    data = services.data

    payload = []
    for line in lines:
        line.candidates = services.retriever.search(query_for(line), top_k=top_k)
        candidates = []
        for c in line.candidates:
            p = data.get_product(c.part_number)
            candidates.append({
                "part_number": c.part_number,
                "catalog_text": c.text,
                "unit": p.unit if p else None,
                "status": p.status if p else None,
            })
        payload.append({
            "line": line.line,
            "as_written": line.as_written,
            "normalized_description": line.description,  # authoritative (chain edits applied)
            "quantity": line.quantity,
            "unit": line.unit,
            "candidates": candidates,
        })

    result = services.llm.complete_json(
        model=services.settings.model_for("rag_select"),
        system=load_prompt("rag_select"),
        prompt="Requested items and their catalog candidates:\n" + json.dumps(payload, indent=2),
        schema=SCHEMA,
    )
    decisions = {int(d["line"]): d for d in result.get("items", [])}

    for line in lines:
        d = decisions.get(line.line)
        allowed = {c.part_number for c in line.candidates}
        if d is None:
            line.add_flag("needs_human_review", "No description match decision was returned.")
            continue
        reason = (d.get("reason") or "").strip()
        pn = d.get("part_number")
        if d["decision"] == "match" and pn in allowed and (product := data.get_product(pn)):
            apply_product(line, product, method="description", confidence=float(d.get("confidence", 0)), services=services)
        elif d["decision"] == "not_carried":
            line.add_flag("not_carried", reason or "No catalog product matches this item.")
        else:
            alts = [a for a in d.get("alternatives") or [] if a in allowed]
            note = reason or "Several catalog products could fit."
            if alts:
                note += f" Candidates: {', '.join(alts)}."
            if d["decision"] == "match":  # model picked something outside the shortlist
                note = f"Model proposed {pn!r}, which is not a retrieved candidate. {note}"
            line.add_flag("needs_human_review", note)
    log.info("[%s] description match resolved %d/%d line(s)", ctx.rfq_id, sum(ln.matched for ln in lines), len(lines))
    return ctx
