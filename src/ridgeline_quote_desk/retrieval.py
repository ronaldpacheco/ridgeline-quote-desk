"""Hybrid retrieval: dense (vector index) + lexical (BM25) fused with RRF, then cross-encoder reranking.

Part descriptions are full of exact tokens (6204-2RS, A42, 1/2-13, MERV 8) that
dense embeddings blur; BM25 catches those, embeddings catch paraphrases
("v-belt" vs "V-belt, classic A section"). The cross-encoder re-scores the
fused shortlist jointly with the query.
"""

from __future__ import annotations

import re
import threading
from collections import defaultdict

from rank_bm25 import BM25Okapi

from .adapters.vector import Embedder, IndexedDoc, Reranker, VectorStore
from .schemas import Candidate

_TOKEN = re.compile(r"[a-z0-9]+(?:[-/.][a-z0-9]+)*")
_FRACTION_WORDS = {"in": "", "inch": "", "inches": "", '"': ""}


def tokenize(text: str) -> list[str]:
    """Lowercase tokens; compound tokens (6204-2rs, 1/2-13) are kept AND split into their parts."""
    text = text.lower().replace('"', " in ")
    tokens: list[str] = []
    for tok in _TOKEN.findall(text):
        if tok in _FRACTION_WORDS:
            continue
        tokens.append(tok)
        parts = re.split(r"[-/.]", tok)
        if len(parts) > 1:
            tokens.extend(p for p in parts if p)
    return tokens


def rrf_fuse(rankings: list[list[str]], k: int = 60) -> list[tuple[str, float]]:
    """Reciprocal rank fusion of several best-first id lists."""
    scores: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking):
            scores[doc_id] += 1.0 / (k + rank + 1)
    return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)


class HybridRetriever:
    def __init__(
        self,
        store: VectorStore,
        embedder: Embedder,
        reranker: Reranker | None,
        dense_top_k: int = 20,
        lexical_top_k: int = 20,
        rrf_k: int = 60,
    ) -> None:
        self.store = store
        self.embedder = embedder
        self.reranker = reranker
        self.dense_top_k = dense_top_k
        self.lexical_top_k = lexical_top_k
        self.rrf_k = rrf_k
        self._lock = threading.Lock()
        self._docs: list[IndexedDoc] | None = None
        self._bm25: BM25Okapi | None = None

    def _ensure_lexical(self) -> None:
        with self._lock:
            if self._bm25 is None:
                self._docs = self.store.documents()
                self._bm25 = BM25Okapi([tokenize(d.text) for d in self._docs])

    def lexical(self, query: str, k: int) -> list[IndexedDoc]:
        self._ensure_lexical()
        assert self._bm25 is not None and self._docs is not None
        scores = self._bm25.get_scores(tokenize(query))
        order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:k]
        return [IndexedDoc(id=self._docs[i].id, text=self._docs[i].text, score=float(scores[i])) for i in order if scores[i] > 0]

    def dense(self, query: str, k: int) -> list[IndexedDoc]:
        return self.store.search(self.embedder.embed_query(query), k)

    def search(self, query: str, top_k: int = 8) -> list[Candidate]:
        dense = self.dense(query, self.dense_top_k)
        lexical = self.lexical(query, self.lexical_top_k)
        texts = {d.id: d.text for d in dense + lexical}
        fused = rrf_fuse([[d.id for d in dense], [d.id for d in lexical]], k=self.rrf_k)
        shortlist = fused[: max(top_k * 2, top_k)]
        if self.reranker is None or not shortlist:
            return [Candidate(part_number=i, text=texts[i], score=s, source="fused") for i, s in shortlist[:top_k]]
        ids = [i for i, _ in shortlist]
        with self._lock:
            scores = self.reranker.score(query, [texts[i] for i in ids])
        ranked = sorted(zip(ids, scores), key=lambda kv: kv[1], reverse=True)[:top_k]
        return [Candidate(part_number=i, text=texts[i], score=s, source="rerank") for i, s in ranked]
