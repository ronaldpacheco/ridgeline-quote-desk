"""Entrypoint 4: deterministic part-number matching.

For every line with an extracted part number:
  1. exact Ridgeline part number in products            -> ridgeline_part_number (1.0)
  2. competitor OR Ridgeline column of cross_reference   -> cross_reference (0.95, lowered by xref notes)
The Ridgeline number is then looked up in products (price, unit, status, replacements).
Lines without a part number, or whose number is unknown, are left for the rag fallback.
"""

from __future__ import annotations

import logging

from ..adapters.data.base import loose_part_number, normalize_part_number
from ..schemas import Candidate, LineResult, RFQContext
from ..services import Services
from .common import apply_product

log = logging.getLogger(__name__)

XREF_CONFIDENCE = 0.95
_NOTE_RULES = (
    # (substring in xref notes, flag or None, confidence cap, needs_review)
    # Caveats like "check thickness" / "pkg qty differs" stay in the line note and are verified
    # against the request by pre_review; only unverified mappings go straight to a human.
    ("close sub", "close_substitute", 0.8, False),
    ("pkg qty", None, 0.85, False),
    ("check", None, 0.85, False),
    ("dup", "xref_unverified", 0.6, True),
    ("confirm", "xref_unverified", 0.6, True),
)


def resolve_part_number(line: LineResult, services: Services) -> bool:
    """Try to match the line by part number. Returns True when the line is resolved (matched or settled for review)."""
    pn = line.part_number
    if not pn:
        return False
    data = services.data

    product = data.get_product(pn)
    if product is not None:
        apply_product(line, product, method="ridgeline_part_number", confidence=1.0, services=services)
        return True

    xrefs = data.cross_references(pn)
    norm, loose = normalize_part_number(pn), loose_part_number(pn)
    competitor_hits = [
        x for x in xrefs
        if normalize_part_number(x.competitor_part_number) == norm or loose_part_number(x.competitor_part_number) == loose
    ]
    ridgeline_hits = [x for x in xrefs if normalize_part_number(x.ridgeline_part_number) == norm]

    if not competitor_hits:
        if ridgeline_hits:
            line.add_flag("unknown_part_number", f"{pn} is in the cross-reference but not in the product catalog.")
            return True
        line.notes.append(f"Part number {pn} not found in the catalog or cross-reference; searched by description.")
        return False

    targets = list(dict.fromkeys(x.ridgeline_part_number for x in competitor_hits))
    if len(targets) > 1:
        line.add_flag(
            "ambiguous_cross_reference",
            f"{pn} cross-references to several Ridgeline parts ({', '.join(targets)}).",
        )
        line.candidates = [
            Candidate(part_number=t, text=(p.search_text if (p := data.get_product(t)) else t), score=0.0, source="xref")
            for t in targets
        ]
        return True

    xref = competitor_hits[0]
    product = data.get_product(xref.ridgeline_part_number)
    if product is None:
        line.add_flag(
            "unknown_part_number",
            f"{pn} cross-references to {xref.ridgeline_part_number}, which is not in the product catalog.",
        )
        return True

    confidence = XREF_CONFIDENCE
    notes = (xref.notes or "").lower()
    pending_flags = []
    for needle, flag, cap, review in _NOTE_RULES:
        if needle in notes:
            confidence = min(confidence, cap)
            pending_flags.append((flag, review))
    apply_product(
        line, product, method="cross_reference", confidence=confidence, services=services,
        note=f"{xref.competitor} {xref.competitor_part_number} cross-references to {xref.ridgeline_part_number}"
        + (f" (xref note: {xref.notes})." if xref.notes else "."),
    )
    for flag, review in pending_flags:
        if flag:
            line.add_flag(flag, review=review)
    return True


def run(ctx: RFQContext, services: Services) -> RFQContext:
    matched = 0
    for line in ctx.lines:
        if line.skip_matching or line.matched:
            continue
        if resolve_part_number(line, services) and line.matched:
            matched += 1
    log.info("[%s] part-number search matched %d/%d line(s)", ctx.rfq_id, matched, len(ctx.lines))
    return ctx
