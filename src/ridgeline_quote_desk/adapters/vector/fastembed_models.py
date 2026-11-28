"""Open-source local embedding and cross-encoder reranking via fastembed (ONNX, CPU)."""

from __future__ import annotations

from typing import Sequence

import numpy as np

from .base import EMBEDDERS, RERANKERS, Embedder, Reranker


@EMBEDDERS.register("fastembed")
class FastEmbedEmbedder(Embedder):
    def __init__(self, model: str) -> None:
        from fastembed import TextEmbedding

        self.model_name = model
        self._model = TextEmbedding(model_name=model)

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        return _normalize(np.array(list(self._model.passage_embed(list(texts))), dtype=np.float32))

    def embed_query(self, text: str) -> np.ndarray:
        return _normalize(np.array(list(self._model.query_embed(text)), dtype=np.float32))[0]


@RERANKERS.register("fastembed_cross_encoder")
class FastEmbedCrossEncoder(Reranker):
    def __init__(self, model: str) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.model_name = model
        self._model = TextCrossEncoder(model_name=model)

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        return [float(s) for s in self._model.rerank(query, list(documents))]


def _normalize(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms
