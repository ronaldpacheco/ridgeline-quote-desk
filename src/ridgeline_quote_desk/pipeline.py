"""In-memory orchestration of the stages.

POC: the RFQContext stays in memory between stages. Production: persist it after
each stage (checkpoint) keyed by rfq_id + stage so a retry resumes idempotently.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Iterable

from .adapters.review import ManualOnlyError
from .schemas import RawRFQ, ReviewIssue, RFQContext
from .services import Services
from .stages import build_quote, extract, hold_review, pre_review, rag, search, setup_vsi, trigger, validate

log = logging.getLogger(__name__)

StageFn = Callable[[RFQContext, Services], RFQContext]

STAGES: list[tuple[str, StageFn]] = [
    ("extract", extract.run),
    ("validate", validate.run),
    ("search", search.run),
    ("rag", rag.run),
    ("pre_review", pre_review.run),
    ("build_quote", build_quote.run),
]
STAGE_NAMES = [name for name, _ in STAGES]


def run_stages(ctx: RFQContext, services: Services, *, start: str = "extract") -> RFQContext:
    """Run stages from `start` until done or halted, then always hold the result for review."""
    begin = STAGE_NAMES.index(start)
    for name, fn in STAGES[begin:]:
        if ctx.halted:
            break
        try:
            ctx = fn(ctx, services)
        except ManualOnlyError:
            raise
        except Exception as exc:  # a failed stage holds the RFQ for review instead of crashing the batch
            log.exception("[%s] stage %s failed", ctx.rfq_id, name)
            issue = ReviewIssue(stage=name, code="stage_error", message=f"{type(exc).__name__}: {exc}", blocking=True)
            ctx.issues.append(issue)
            ctx.status = "held_for_review"
            ctx.review_packets.append(services.review.submit(ctx, name, [issue], resubmittable=True))
            break
    hold_review.run(ctx, services)
    return ctx


def process_raw(raw: RawRFQ, services: Services) -> RFQContext:
    return run_stages(RFQContext(rfq_id=raw.rfq_id, raw=raw), services)


def ensure_vector_index(services: Services) -> None:
    if not services.vector_store.exists():
        log.info("Vector index missing; building it now")
        setup_vsi.run(services)


def run_all(services: Services, only: Iterable[str] | None = None, *, fresh: bool = True) -> list[RFQContext]:
    """Full pipeline for every request the trigger returns."""
    ensure_vector_index(services)
    raws = trigger.run(services, only)
    if fresh:
        # a new intake starts a new review history (prod: idempotency keys decide this instead)
        for raw in raws:
            services.review.reset(raw.rfq_id)
    services.retriever  # warm the shared retriever once, before the worker threads
    workers = max(1, int(services.settings.pipeline.get("max_workers", 1)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda r: process_raw(r, services), raws))


def resubmit(packet: str | Path, services: Services) -> RFQContext:
    """Send a human-corrected review packet back through validation and the rest of the pipeline."""
    ctx, extracted = services.review.load_packet(packet)
    ctx.extracted = extracted
    ctx.quote = None
    ctx.issues = []
    ctx.status = "in_progress"
    ctx = validate.run(ctx, services, resubmission=True)
    return run_stages(ctx, services, start="search")
