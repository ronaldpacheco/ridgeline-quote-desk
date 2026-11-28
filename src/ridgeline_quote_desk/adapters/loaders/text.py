from __future__ import annotations

from pathlib import Path

from .base import LOADERS, DocumentLoader, LoadedDocument


@LOADERS.register("txt", "text", "eml", "md", "csv")
class TextLoader(DocumentLoader):
    content_type = "text"

    def load(self, path: Path) -> LoadedDocument:
        raw = path.read_bytes()
        for encoding in ("utf-8", "cp1252", "latin-1"):
            try:
                return LoadedDocument(text=raw.decode(encoding), metadata={"encoding": encoding})
            except UnicodeDecodeError:
                continue
        raise ValueError(f"Could not decode {path}")
