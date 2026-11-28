"""Pydantic models shared by every stage.

`RFQContext` is the single object that flows through the pipeline. In this POC
it lives in memory (and can be dumped/loaded as JSON between CLI entrypoints);
in production it is what gets checkpointed between stages.
"""

from __future__ import annotations

import copy
from typing import Any, Literal

from pydantic import BaseModel, Field

MatchMethod = Literal["ridgeline_part_number", "cross_reference", "description", "llm"]
Status = Literal["in_progress", "held_for_review", "manual_only", "complete"]


# --------------------------------------------------------------------------- reference data
class Product(BaseModel):
    part_number: str
    description: str
    category: str
    unit: str
    list_price: float
    status: str
    replaced_by: str | None = None
    primary_warehouse: str | None = None

    @property
    def search_text(self) -> str:
        """The sentence embedded in the vector index: "Description - Category"."""
        return f"{self.description} - {self.category}"


class CrossReference(BaseModel):
    competitor: str
    competitor_part_number: str
    ridgeline_part_number: str
    notes: str | None = None
    last_verified: str | None = None


class Customer(BaseModel):
    customer_id: str
    name: str
    region: str | None = None
    pricing_tier: str = "standard"


# --------------------------------------------------------------------------- stage 1: trigger
class RawRFQ(BaseModel):
    rfq_id: str
    source: str
    content_type: str
    text: str
    metadata: dict[str, Any] = Field(default_factory=dict)


# --------------------------------------------------------------------------- stage 2/3: extract + validate
class ExtractedLine(BaseModel):
    """One requested item, normalized by the extraction LLM."""

    line: int = Field(description="1-based position of the item in the request")
    as_written: str = Field(description="The item exactly as the customer wrote it (verbatim, one line)")
    quantity: float | None = Field(description="Requested quantity as a number; null if not stated")
    unit: str | None = Field(description="Customer unit of measure normalized to EA, BX, CS, PR, FT, PAIL, GAL, RL, SET, PK; null if not stated")
    part_number: str | None = Field(description="Any part number written for the item (Ridgeline RL###### or a competitor number); null if none")
    description: str | None = Field(
        description="Self-contained product description. Resolve references to other lines "
        "(e.g. 'same as above but 1/2\"') into a full description. Null only if there is nothing to describe."
    )
    ambiguity: str | None = Field(
        default=None,
        description="Why this item cannot be identified from the request alone (e.g. refers to a previous "
        "order, 'the usual', vague quantity). Null when the item is clear.",
    )


class ExtractedRFQ(BaseModel):
    customer_name: str | None = Field(description="Requesting company name (from signature, letterhead or email domain)")
    contact_name: str | None = Field(default=None, description="Person requesting the quote")
    contact_email: str | None = Field(default=None, description="Requester email address")
    lines: list[ExtractedLine] = Field(description="Requested items in document order, final version only")
    non_item_rows: list[str] = Field(
        default_factory=list,
        description="Rows inside the item table/list that are not items (delivery notes, comments)",
    )


# --------------------------------------------------------------------------- stage 4/5: matching
class Candidate(BaseModel):
    part_number: str
    text: str
    score: float
    source: str  # dense | lexical | fused | rerank


class LineResult(BaseModel):
    """Working state of one line as it moves through matching and review."""

    line: int
    as_written: str
    quantity: float | None = None
    unit: str | None = None
    part_number: str | None = None
    description: str | None = None
    ambiguity: str | None = None

    ridgeline_part_number: str | None = None
    match_method: MatchMethod | None = None
    confidence: float | None = None
    needs_review: bool = False
    flags: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    product: Product | None = None
    candidates: list[Candidate] = Field(default_factory=list)
    skip_matching: bool = False
    pre_review: Literal["pass", "fail"] | None = None

    @classmethod
    def from_extracted(cls, item: ExtractedLine) -> "LineResult":
        return cls(**item.model_dump())

    def add_flag(self, flag: str, note: str | None = None, *, review: bool = True) -> None:
        if flag not in self.flags:
            self.flags.append(flag)
        if note and note not in self.notes:
            self.notes.append(note)
        if review:
            self.needs_review = True

    @property
    def matched(self) -> bool:
        return self.ridgeline_part_number is not None


# --------------------------------------------------------------------------- review
class ReviewIssue(BaseModel):
    stage: str
    code: str
    message: str
    line: int | None = None
    blocking: bool = False  # True halts the whole RFQ, False only affects the line


# --------------------------------------------------------------------------- stage 7: quote
class QuoteLine(BaseModel):
    line: int
    part_number: str
    description: str
    quantity: float
    unit: str
    unit_price: float
    extended_price: float
    note: str | None = None


class Quote(BaseModel):
    rfq_id: str
    customer_id: str | None
    customer_name: str | None
    lines: list[QuoteLine]
    excluded_lines: list[int] = Field(default_factory=list)
    subtotal: float
    text: str  # rendered quote document (markdown)


# --------------------------------------------------------------------------- pipeline context
class RFQContext(BaseModel):
    rfq_id: str
    raw: RawRFQ | None = None
    extracted: dict[str, Any] | None = None  # raw LLM output, before validation
    rfq: ExtractedRFQ | None = None  # validated
    customer: Customer | None = None
    lines: list[LineResult] = Field(default_factory=list)
    issues: list[ReviewIssue] = Field(default_factory=list)
    flag_count: int = 0
    status: Status = "in_progress"
    quote: Quote | None = None
    review_packets: list[str] = Field(default_factory=list)

    @property
    def halted(self) -> bool:
        return self.status in ("held_for_review", "manual_only")

    def line(self, number: int) -> LineResult | None:
        return next((ln for ln in self.lines if ln.line == number), None)


# --------------------------------------------------------------------------- stage 8: output file
class OutputLine(BaseModel):
    line: int
    as_written: str
    quantity: float | None
    unit: str | None
    ridgeline_part_number: str | None
    match_method: MatchMethod | None
    confidence: float | None
    needs_review: bool
    flags: list[str]
    note: str | None = None


class OutputDocument(BaseModel):
    rfq_id: str
    customer_id: str | None
    customer_name: str | None = None
    lines: list[OutputLine]
    non_item_rows: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- helpers
def llm_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema for structured LLM output, with $refs inlined and titles stripped."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(copy.deepcopy(defs[node["$ref"].split("/")[-1]]))
            return {k: resolve(v) for k, v in node.items() if k not in ("title", "default")}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    return resolve(schema)
