"""Vector-search adapters: embedder, reranker and the vector store itself."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Sequence

import numpy as np
from pydantic import BaseModel

from ...registry import Registry


class IndexedDoc(BaseModel):
    id: str
    text: str
    score: float = 0.0


class Embedder(ABC):
    @abstractmethod
    def embed_documents(self, texts: Sequence[str]) -> np.ndarray: ...

    @abstractmethod
    def embed_query(self, text: str) -> np.ndarray: ...


class Reranker(ABC):
    @abstractmethod
    def score(self, query: str, documents: Sequence[str]) -> list[float]: ...


class VectorStore(ABC):
    @abstractmethod
    def build(self, ids: Sequence[str], texts: Sequence[str], vectors: np.ndarray) -> int:
        """(Re)create the index. Returns the number of rows written."""

    @abstractmethod
    def search(self, vector: np.ndarray, k: int) -> list[IndexedDoc]:
        """Nearest neighbours, best first, score = cosine similarity."""

    @abstractmethod
    def documents(self) -> list[IndexedDoc]:
        """Every stored document (used to build the lexical side of hybrid search)."""

    @abstractmethod
    def exists(self) -> bool: ...


EMBEDDERS: Registry[Embedder] = Registry("embedder")
RERANKERS: Registry[Reranker] = Registry("reranker")
VECTOR_STORES: Registry[VectorStore] = Registry("vector_store")
