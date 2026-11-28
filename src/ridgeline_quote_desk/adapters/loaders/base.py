"""Document loaders turn an incoming file into raw text. One loader per file type.

The trigger stage detects the content type of a file and asks the LOADERS
registry for the matching loader. Supporting a new format = one new class.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from ...registry import Registry

if TYPE_CHECKING:
    from ...services import Services


class LoadedDocument(BaseModel):
    text: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class DocumentLoader(ABC):
    content_type: str = "unknown"

    def __init__(self, services: "Services | None" = None) -> None:
        self.services = services

    @abstractmethod
    def load(self, path: Path) -> LoadedDocument: ...


LOADERS: Registry[DocumentLoader] = Registry("loader")

_MAGIC = (
    (b"%PDF", "pdf"),
    (b"\x89PNG", "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"GIF8", "gif"),
)
_ZIP_MAGIC = b"PK\x03\x04"


def detect_content_type(path: Path) -> str:
    """Identify a file's type from its leading bytes, falling back to the extension."""
    with open(path, "rb") as fh:
        head = fh.read(8)
    for magic, kind in _MAGIC:
        if head.startswith(magic):
            return kind
    ext = path.suffix.lower().lstrip(".")
    if head.startswith(_ZIP_MAGIC):
        return ext if ext in ("xlsx", "xlsm") else "xlsx"
    return ext or "txt"
