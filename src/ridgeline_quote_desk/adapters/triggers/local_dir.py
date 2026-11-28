"""POC trigger: every file in a local directory is an incoming RFQ."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from .base import TRIGGERS, IncomingRequest, TriggerAdapter


@TRIGGERS.register("local_dir")
class LocalDirTrigger(TriggerAdapter):
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def poll(self, only: Iterable[str] | None = None) -> list[IncomingRequest]:
        if not self.path.is_dir():
            raise FileNotFoundError(f"Trigger directory not found: {self.path}")
        wanted = {w for w in only} if only else None
        requests = []
        for file in sorted(self.path.iterdir()):
            if not file.is_file() or file.name.startswith("."):
                continue
            if wanted and file.stem not in wanted and file.name not in wanted:
                continue
            requests.append(IncomingRequest(rfq_id=file.stem, path=file, filename=file.name))
        return requests
