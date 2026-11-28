"""Helpers shared by the matching stages (search + rag)."""

from __future__ import annotations

import logging

from ..schemas import LineResult, MatchMethod, Product
from ..services import Services

log = logging.getLogger(__name__)

UNIT_ALIASES = {
    "EA": "EA", "EACH": "EA", "PC": "EA", "PCS": "EA", "PIECE": "EA", "PIECES": "EA", "UNIT": "EA", "UNITS": "EA",
    "BX": "BX", "BOX": "BX", "BOXES": "BX",
    "CS": "CS", "CASE": "CS", "CASES": "CS",
    "PR": "PR", "PAIR": "PR", "PAIRS": "PR",
    "FT": "FT", "FOOT": "FT", "FEET": "FT",
    "PAIL": "PAIL", "PAILS": "PAIL", "GAL": "GAL", "GALLON": "GAL", "GALLONS": "GAL",
    "RL": "RL", "ROLL": "RL", "ROLLS": "RL", "SET": "SET", "SETS": "SET", "PK": "PK", "PACK": "PK", "PACKS": "PK",
}


def normalize_unit(unit: str | None) -> str | None:
    if not unit:
        return None
    key = unit.strip().upper().rstrip(".")
    return UNIT_ALIASES.get(key, key)


def apply_product(
    line: LineResult,
    product: Product,
    *,
    method: MatchMethod,
    confidence: float,
    services: Services,
    note: str | None = None,
) -> None:
    """Attach a catalog product to a line: follow replacement chains, check status/unit, apply the confidence gate."""
    data = services.data
    seen: set[str] = set()
    while product.status != "active" and product.replaced_by and product.part_number not in seen:
        seen.add(product.part_number)
        replacement = data.get_product(product.replaced_by)
        if replacement is None:
            break
        line.add_flag(
            "discontinued_replaced",
            f"{product.part_number} is {product.status}; substituted with its replacement {replacement.part_number}.",
            review=False,
        )
        product = replacement
    if product.status != "active":
        line.add_flag("inactive_product", f"{product.part_number} is {product.status} and has no replacement.")

    line.ridgeline_part_number = product.part_number
    line.product = product
    line.match_method = method
    line.confidence = round(max(0.0, min(1.0, confidence)), 3)
    if note:
        line.notes.append(note)

    customer_unit = normalize_unit(line.unit)
    if customer_unit and customer_unit != product.unit:
        line.notes.append(f"Customer unit {customer_unit}; Ridgeline sells {product.part_number} per {product.unit}.")

    threshold = float(services.settings.review["confidence_threshold"])
    if line.confidence < threshold:
        line.add_flag("low_confidence", f"Match confidence {line.confidence:.2f} is below {threshold:.2f}.")
