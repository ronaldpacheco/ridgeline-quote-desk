"""Dependency container: builds each adapter from config.yaml via its registry (lazily)."""

from __future__ import annotations

import threading
from functools import cached_property

from . import adapters  # noqa: F401  (registers built-in adapters)
from .adapters.data import DATA_STORES, ReferenceData
from .adapters.llm import LLM_PROVIDERS, LLMProvider
from .adapters.review import REVIEW_QUEUES, ReviewQueue
from .adapters.triggers import TRIGGERS, TriggerAdapter
from .adapters.vector import EMBEDDERS, RERANKERS, VECTOR_STORES, Embedder, Reranker, VectorStore
from .config import Settings


class Services:
    def __init__(self, settings: Settings, *, llm: LLMProvider | None = None) -> None:
        self.settings = settings
        self._lock = threading.RLock()
        if llm is not None:
            self.__dict__["llm"] = llm

    @cached_property
    def llm(self) -> LLMProvider:
        key = self.settings.llm["provider"]
        opts = dict((self.settings.llm.get("providers") or {}).get(key) or {})
        return LLM_PROVIDERS.create(key, **opts)

    @cached_property
    def data(self) -> ReferenceData:
        key, opts = self.settings.adapter_options("data")
        return DATA_STORES.create(key, **{k: self.settings.path(v) for k, v in opts.items()})

    @cached_property
    def trigger(self) -> TriggerAdapter:
        key, opts = self.settings.adapter_options("trigger")
        if "path" in opts:
            opts["path"] = self.settings.path(opts["path"])
        return TRIGGERS.create(key, **opts)

    @cached_property
    def review(self) -> ReviewQueue:
        key, opts = self.settings.adapter_options("review")
        if "path" in opts:
            opts["path"] = self.settings.path(opts["path"])
        return REVIEW_QUEUES.create(key, **opts)

    @cached_property
    def vector_store(self) -> VectorStore:
        key, opts = self.settings.adapter_options("vector_index")
        if "uri" in opts:
            opts["uri"] = self.settings.path(opts["uri"])
        return VECTOR_STORES.create(key, **opts)

    @cached_property
    def embedder(self) -> Embedder:
        return EMBEDDERS.create(self.settings.vector_index["embedder"], model=self.settings.model_for("embedding"))

    @cached_property
    def reranker(self) -> Reranker:
        return RERANKERS.create(self.settings.vector_index["reranker"], model=self.settings.model_for("reranker"))

    @cached_property
    def retriever(self):
        from .retrieval import HybridRetriever

        with self._lock:  # ONNX model loading is not something to do twice concurrently
            s = self.settings.search
            return HybridRetriever(
                store=self.vector_store,
                embedder=self.embedder,
                reranker=self.reranker,
                dense_top_k=s["dense_top_k"],
                lexical_top_k=s["lexical_top_k"],
                rrf_k=s["rrf_k"],
            )
