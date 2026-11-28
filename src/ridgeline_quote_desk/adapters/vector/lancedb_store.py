"""LanceDB: open-source, embedded vector database stored as files in the repo (.vsi/)."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

import numpy as np

from .base import VECTOR_STORES, IndexedDoc, VectorStore


@VECTOR_STORES.register("lancedb")
class LanceDBStore(VectorStore):
    def __init__(self, uri: str | Path, table: str = "products") -> None:
        import lancedb

        self.uri = Path(uri)
        self.table_name = table
        self.uri.mkdir(parents=True, exist_ok=True)
        self._db = lancedb.connect(str(self.uri))

    def _table_names(self) -> list[str]:
        result = self._db.list_tables() if hasattr(self._db, "list_tables") else self._db.table_names()
        names = getattr(result, "tables", result)
        return list(names)

    def exists(self) -> bool:
        return self.table_name in self._table_names()

    def build(self, ids: Sequence[str], texts: Sequence[str], vectors: np.ndarray) -> int:
        rows = [
            {"id": i, "text": t, "vector": v.astype(np.float32).tolist()}
            for i, t, v in zip(ids, texts, vectors, strict=True)
        ]
        self._db.create_table(self.table_name, data=rows, mode="overwrite")
        return len(rows)

    def _table(self):
        if not self.exists():
            raise FileNotFoundError(
                f"Vector index '{self.table_name}' not found in {self.uri}. Run `uv run rfq setup-vsi` first."
            )
        return self._db.open_table(self.table_name)

    def search(self, vector: np.ndarray, k: int) -> list[IndexedDoc]:
        hits = self._table().search(np.asarray(vector, dtype=np.float32).tolist()).limit(k).to_list()
        # vectors are unit-normalized, so squared L2 distance d = 2 - 2*cos  ->  cos = 1 - d/2
        return [IndexedDoc(id=h["id"], text=h["text"], score=1.0 - float(h["_distance"]) / 2.0) for h in hits]

    def documents(self) -> list[IndexedDoc]:
        table = self._table().to_arrow().select(["id", "text"]).to_pylist()
        return [IndexedDoc(id=r["id"], text=r["text"]) for r in table]
