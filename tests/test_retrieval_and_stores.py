import numpy as np

from ridgeline_quote_desk.adapters.vector.lancedb_store import LanceDBStore
from ridgeline_quote_desk.retrieval import rrf_fuse, tokenize


def test_tokenize_keeps_compound_tokens_and_parts():
    toks = tokenize('6204-2RS brgs 1/2-13 x 2"')
    assert "6204-2rs" in toks and "6204" in toks and "2rs" in toks and "1/2-13" in toks and "13" in toks


def test_rrf_rewards_agreement():
    fused = dict(rrf_fuse([["a", "b", "c"], ["b", "a", "d"]], k=60))
    assert fused["a"] == fused["b"] > fused["c"] == fused["d"]


def test_hybrid_retriever_finds_exact_spec(services):
    top = services.retriever.search("6204-2RS sealed bearing", top_k=3)
    assert top[0].part_number == "RL171482"
    top = services.retriever.search("A42 v-belt", top_k=3)
    assert top[0].part_number == "RL112676"


def test_lancedb_store_roundtrip(tmp_path):
    store = LanceDBStore(uri=tmp_path / "db", table="t")
    assert not store.exists()
    vecs = np.eye(3, dtype=np.float32)
    assert store.build(["a", "b", "c"], ["alpha", "beta", "gamma"], vecs) == 3
    assert store.exists()
    hits = store.search(np.array([0, 1, 0], dtype=np.float32), 2)
    assert hits[0].id == "b" and abs(hits[0].score - 1.0) < 1e-5
    assert {d.id for d in store.documents()} == {"a", "b", "c"}


def test_setup_vsi_embeds_description_dash_category(settings, services):
    from ridgeline_quote_desk.stages import setup_vsi

    store = LanceDBStore(uri=settings.path(settings.vector_index["lancedb"]["uri"]), table="products")
    services.__dict__["vector_store"] = store
    info = setup_vsi.run(services)
    assert info["rows"] == 200
    docs = {d.id: d.text for d in store.documents()}
    assert docs["RL171482"] == "Deep groove ball bearing 6204-2RS, rubber sealed both sides - Bearings"
