"""Entrypoint 0: build the product vector-search index (LanceDB on disk, fastembed embeddings).

Each product is embedded as one sentence, "Description - Category", keyed by its part number.
No chunking: every document is a single short sentence.
"""

from __future__ import annotations

import logging
from typing import Any

from ..services import Services

log = logging.getLogger(__name__)


def run(services: Services) -> dict[str, Any]:
    products = services.data.products()
    ids = [p.part_number for p in products]
    texts = [p.search_text for p in products]
    log.info("Embedding %d products with %s", len(texts), services.settings.model_for("embedding"))
    vectors = services.embedder.embed_documents(texts)
    rows = services.vector_store.build(ids, texts, vectors)
    info = {
        "rows": rows,
        "dimensions": int(vectors.shape[1]) if rows else 0,
        "embedding_model": services.settings.model_for("embedding"),
        "store": services.settings.vector_index["adapter"],
        "location": str(services.settings.path(services.settings.vector_index["lancedb"]["uri"])),
    }
    log.info("Vector index ready: %s", info)
    return info
