from __future__ import annotations

from pathlib import Path

import pdfplumber

from .base import LOADERS, DocumentLoader, LoadedDocument


@LOADERS.register("pdf")
class PdfLoader(DocumentLoader):
    """Text-layer PDF loader. Tables are also rendered as pipe-separated rows to keep columns intact."""

    content_type = "pdf"

    def load(self, path: Path) -> LoadedDocument:
        parts: list[str] = []
        n_tables = 0
        with pdfplumber.open(path) as pdf:
            for i, page in enumerate(pdf.pages, 1):
                parts.append(f"=== Page {i} ===\n{page.extract_text() or ''}")
                for table in page.extract_tables():
                    n_tables += 1
                    rows = [" | ".join("" if c is None else str(c).strip() for c in row) for row in table]
                    parts.append(
                        f"--- Page {i}, table {n_tables} (same content as above, column-aligned) ---\n"
                        + "\n".join(rows)
                    )
            pages = len(pdf.pages)
        text = "\n\n".join(parts).strip()
        if not text:
            raise ValueError("PDF has no text layer (scanned PDF needs an OCR/vision loader)")
        return LoadedDocument(text=text, metadata={"pages": pages, "tables": n_tables})
