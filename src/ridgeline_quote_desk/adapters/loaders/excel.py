from __future__ import annotations

from pathlib import Path

import openpyxl

from .base import LOADERS, DocumentLoader, LoadedDocument


@LOADERS.register("xlsx", "xlsm")
class ExcelLoader(DocumentLoader):
    """Renders every non-empty row of every sheet as `Row N: a | b | c`."""

    content_type = "xlsx"

    def load(self, path: Path) -> LoadedDocument:
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        parts: list[str] = []
        try:
            for ws in wb.worksheets:
                rows = []
                for idx, row in enumerate(ws.iter_rows(values_only=True), 1):
                    cells = ["" if v is None else str(v).strip() for v in row]
                    if any(cells):
                        while cells and not cells[-1]:
                            cells.pop()
                        rows.append(f"Row {idx}: " + " | ".join(cells))
                parts.append(f"=== Sheet: {ws.title} ===\n" + "\n".join(rows))
        finally:
            wb.close()
        return LoadedDocument(text="\n\n".join(parts), metadata={"sheets": len(parts)})
