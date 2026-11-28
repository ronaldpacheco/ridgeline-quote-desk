"""CSV-backed reference data (POC)."""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path

from rapidfuzz import fuzz, process

from ...schemas import CrossReference, Customer, Product
from .base import DATA_STORES, ReferenceData, loose_part_number, normalize_part_number

_COMPANY_SUFFIXES = (" inc", " inc.", " llc", " co", " co.", " corp", " ltd", " company")


def _read(path: Path) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as fh:
        return [{k: (v.strip() if v is not None else "") for k, v in row.items()} for row in csv.DictReader(fh)]


def _clean_company(name: str) -> str:
    n = name.lower().strip()
    for suffix in _COMPANY_SUFFIXES:
        if n.endswith(suffix):
            n = n[: -len(suffix)]
    return n.strip(" ,.")


@DATA_STORES.register("csv")
class CsvReferenceData(ReferenceData):
    def __init__(self, products: str | Path, cross_reference: str | Path, customers: str | Path) -> None:
        self._products = [
            Product(
                **{**row, "list_price": float(row["list_price"] or 0), "replaced_by": row.get("replaced_by") or None}
            )
            for row in _read(Path(products))
        ]
        self._by_pn = {normalize_part_number(p.part_number): p for p in self._products}
        self._xrefs = [
            CrossReference(**{k: (v or None) if k in ("notes", "last_verified") else v for k, v in row.items()})
            for row in _read(Path(cross_reference))
        ]
        self._xref_index: dict[str, list[CrossReference]] = defaultdict(list)
        for x in self._xrefs:
            for key in {
                normalize_part_number(x.competitor_part_number),
                loose_part_number(x.competitor_part_number),
                normalize_part_number(x.ridgeline_part_number),
            }:
                self._xref_index[key].append(x)
        self._customers = [Customer(**row) for row in _read(Path(customers))]

    # products ---------------------------------------------------------------
    def products(self) -> list[Product]:
        return list(self._products)

    def get_product(self, part_number: str) -> Product | None:
        return self._by_pn.get(normalize_part_number(part_number))

    # cross reference --------------------------------------------------------
    def cross_references(self, part_number: str) -> list[CrossReference]:
        hits = self._xref_index.get(normalize_part_number(part_number)) or self._xref_index.get(
            loose_part_number(part_number), []
        )
        # dedupe while keeping order
        seen, out = set(), []
        for x in hits:
            key = (x.competitor_part_number, x.ridgeline_part_number)
            if key not in seen:
                seen.add(key)
                out.append(x)
        return out

    # customers --------------------------------------------------------------
    def customers(self) -> list[Customer]:
        return list(self._customers)

    def find_customer(self, name: str | None, email: str | None = None) -> tuple[Customer | None, float]:
        choices = {c.customer_id: _clean_company(c.name) for c in self._customers}
        best: tuple[Customer | None, float] = (None, 0.0)
        queries = []
        if name:
            queries.append(_clean_company(name))
        if email and "@" in email:
            # lakeshorefoods.example -> "lakeshorefoods"
            queries.append(email.split("@", 1)[1].split(".")[0])
        for q in queries:
            match = process.extractOne(q, choices, scorer=fuzz.token_set_ratio)
            if match is None:
                continue
            # compare squashed forms too so domains like "granitepeakmining" score well
            squashed = fuzz.ratio(q.replace(" ", ""), match[0].replace(" ", ""))
            score = max(float(match[1]), float(squashed))
            if score > best[1]:
                best = (next(c for c in self._customers if c.customer_id == match[2]), score)
        return best
