"""Trigger adapters: where incoming RFQs come from (local folder, webhook, SFTP, mailbox...)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Iterable

from pydantic import BaseModel

from ...registry import Registry


class IncomingRequest(BaseModel):
    """A request that arrived through a trigger, before its content is loaded."""

    rfq_id: str
    path: Path
    filename: str


class TriggerAdapter(ABC):
    @abstractmethod
    def poll(self, only: Iterable[str] | None = None) -> list[IncomingRequest]:
        """Return the pending requests (optionally only those whose rfq_id/filename is in `only`)."""


TRIGGERS: Registry[TriggerAdapter] = Registry("trigger")
