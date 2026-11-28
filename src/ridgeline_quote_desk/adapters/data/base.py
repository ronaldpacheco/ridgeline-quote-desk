"""Reference-data adapters (products, cross-reference, customers).

The pipeline only talks to `ReferenceData`; the CSV implementation is the POC
backend and can be replaced by a database/ERP adapter without touching stages.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod

from ...registry import Registry
from ...schemas import CrossReference, Customer, Product

_NON_ALNUM = re.compile(r"[^A-Z0-9]")


def normalize_part_number(value: str) -> str:
    """Upper-case, whitespace-free form used for exact lookups."""
    return re.sub(r"\s+", "", value or "").upper()


def loose_part_number(value: str) -> str:
    """Punctuation-insensitive form (APX-BB-6206ZZ == APXBB6206ZZ) used as a fallback lookup."""
    return _NON_ALNUM.sub("", (value or "").upper())


class ReferenceData(ABC):
    @abstractmethod
    def products(self) -> list[Product]: ...

    @abstractmethod
    def get_product(self, part_number: str) -> Product | None: ...

    @abstractmethod
    def cross_references(self, part_number: str) -> list[CrossReference]:
        """Rows whose competitor part number OR Ridgeline part number equals `part_number`."""

    @abstractmethod
    def customers(self) -> list[Customer]: ...

    @abstractmethod
    def find_customer(self, name: str | None, email: str | None = None) -> tuple[Customer | None, float]:
        """Best customer match for a free-text name / email, with a 0-100 score."""


DATA_STORES: Registry[ReferenceData] = Registry("data")
