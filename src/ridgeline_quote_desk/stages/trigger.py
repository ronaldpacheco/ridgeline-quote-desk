"""Entrypoint 1: pull incoming requests from the trigger adapter and load each one as raw text.

The trigger adapter (config: trigger.adapter) says WHERE requests come from; the file's
detected content type picks the loader from the LOADERS registry (HOW to read it).
"""

from __future__ import annotations

import logging
from typing import Iterable

from ..adapters.loaders import LOADERS, detect_content_type
from ..adapters.triggers import IncomingRequest
from ..schemas import RawRFQ
from ..services import Services

log = logging.getLogger(__name__)


def load_request(request: IncomingRequest, services: Services) -> RawRFQ:
    kind = detect_content_type(request.path)
    metadata: dict = {"filename": request.filename}
    try:
        loader_cls = LOADERS.get(kind)
        metadata["loader"] = loader_cls.__name__
        doc = loader_cls(services).load(request.path)
        text = doc.text
        metadata.update(doc.metadata)
    except Exception as exc:  # unreadable file -> empty text; validate raises it for human review
        log.warning("Could not load %s (%s): %s", request.filename, kind, exc)
        text = ""
        metadata["load_error"] = f"{type(exc).__name__}: {exc}"
    return RawRFQ(rfq_id=request.rfq_id, source=str(request.path), content_type=kind, text=text, metadata=metadata)


def run(services: Services, only: Iterable[str] | None = None) -> list[RawRFQ]:
    requests = services.trigger.poll(only)
    log.info("Trigger returned %d request(s)", len(requests))
    return [load_request(r, services) for r in requests]
