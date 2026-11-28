from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np
import pytest

from ridgeline_quote_desk.adapters.llm import LLMProvider
from ridgeline_quote_desk.adapters.vector import Embedder, IndexedDoc, VectorStore
from ridgeline_quote_desk.config import load_settings
from ridgeline_quote_desk.retrieval import HybridRetriever
from ridgeline_quote_desk.services import Services

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data"
RFQS = DATA / "rfqs"


class FakeLLM(LLMProvider):
    """Routes calls by the shape of the requested schema; handlers get (prompt, schema, images)."""

    def __init__(self, **handlers: Callable[..., dict]) -> None:
        self.handlers = handlers
        self.calls: list[dict[str, Any]] = []

    @staticmethod
    def kind(schema: dict) -> str:
        props = schema.get("properties", {})
        if "customer_name" in props:
            return "extract"
        if "legibility_issues" in props:
            return "vision"
        if "greeting" in props:
            return "build_quote"
        item_props = props.get("items", {}).get("items", {}).get("properties", {})
        if "decision" in item_props:
            return "rag_select"
        if "verdict" in item_props:
            return "pre_review"
        raise AssertionError(f"unknown schema {schema}")

    def complete_json(self, *, model, system, prompt, schema, images: Sequence[Path] = ()):
        kind = self.kind(schema)
        self.calls.append({"kind": kind, "model": model, "prompt": prompt, "images": list(images)})
        if kind not in self.handlers:
            raise AssertionError(f"FakeLLM has no handler for {kind}")
        return self.handlers[kind](prompt=prompt, schema=schema, images=images)


class HashEmbedder(Embedder):
    """Deterministic bag-of-words hashing embedder (no model download)."""

    dim = 256

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        for tok in re.findall(r"[a-z0-9]+", text.lower()):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % self.dim] += 1.0
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed_documents(self, texts):
        return np.stack([self._vec(t) for t in texts])

    def embed_query(self, text):
        return self._vec(text)


class MemoryStore(VectorStore):
    def __init__(self) -> None:
        self.ids: list[str] = []
        self.texts: list[str] = []
        self.vectors: np.ndarray | None = None

    def build(self, ids, texts, vectors):
        self.ids, self.texts, self.vectors = list(ids), list(texts), np.asarray(vectors)
        return len(self.ids)

    def search(self, vector, k):
        sims = self.vectors @ vector
        order = np.argsort(-sims)[:k]
        return [IndexedDoc(id=self.ids[i], text=self.texts[i], score=float(sims[i])) for i in order]

    def documents(self):
        return [IndexedDoc(id=i, text=t) for i, t in zip(self.ids, self.texts)]

    def exists(self):
        return self.vectors is not None


@pytest.fixture
def settings(tmp_path):
    s = load_settings(REPO / "config.yaml")
    s.review["filesystem"]["path"] = str(tmp_path / "review")
    s.output["path"] = str(tmp_path / "outputs")
    s.output["quotes_path"] = str(tmp_path / "outputs" / "quotes")
    s.vector_index["lancedb"]["uri"] = str(tmp_path / "vsi")
    s.pipeline["max_workers"] = 1
    return s


def make_services(settings, llm: LLMProvider | None = None) -> Services:
    services = Services(settings, llm=llm or FakeLLM())
    store, embedder = MemoryStore(), HashEmbedder()
    products = services.data.products()
    store.build([p.part_number for p in products], [p.search_text for p in products],
                embedder.embed_documents([p.search_text for p in products]))
    services.__dict__["vector_store"] = store
    services.__dict__["embedder"] = embedder
    services.__dict__["retriever"] = HybridRetriever(store=store, embedder=embedder, reranker=None)
    return services


@pytest.fixture
def services(settings):
    return make_services(settings)
