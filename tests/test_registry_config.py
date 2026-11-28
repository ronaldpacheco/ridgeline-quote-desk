import pytest

from ridgeline_quote_desk.adapters.data import DATA_STORES
from ridgeline_quote_desk.adapters.llm import LLM_PROVIDERS
from ridgeline_quote_desk.adapters.loaders import LOADERS
from ridgeline_quote_desk.adapters.triggers import TRIGGERS
from ridgeline_quote_desk.registry import Registry, RegistryError


def test_registry_register_get_and_errors():
    reg: Registry[object] = Registry("thing")

    @reg.register("a", ".B")
    class A:
        def __init__(self, x=1):
            self.x = x

    assert reg.get("A") is A and reg.get("b") is A
    assert reg.create("a", x=5).x == 5
    assert "a" in reg and reg.keys() == ["a", "b"]
    with pytest.raises(RegistryError, match="No thing adapter"):
        reg.get("zzz")
    with pytest.raises(RegistryError, match="already registered"):
        reg.register("a")(type("Other", (), {}))


def test_builtin_adapters_registered():
    for key in ("txt", "pdf", "xlsx", "png", "jpg"):
        assert key in LOADERS
    assert "local_dir" in TRIGGERS
    assert "csv" in DATA_STORES
    assert {"claude_cli", "anthropic_api"} <= set(LLM_PROVIDERS.keys())


def test_models_come_from_config(settings):
    for role in ("extract", "vision", "rag_select", "pre_review", "build_quote", "embedding", "reranker"):
        assert settings.model_for(role)
    assert settings.model_for("extract") == "claude-opus-5-5"
    with pytest.raises(KeyError):
        settings.model_for("nope")


def test_model_swap_is_config_only(settings, services):
    from tests.conftest import FakeLLM, make_services
    from ridgeline_quote_desk.schemas import RawRFQ, RFQContext
    from ridgeline_quote_desk.stages import extract

    settings.models["extract"] = "some-other-model"
    llm = FakeLLM(extract=lambda **_: {"customer_name": "X", "lines": []})
    svc = make_services(settings, llm)
    extract.run(RFQContext(rfq_id="r", raw=RawRFQ(rfq_id="r", source="s", content_type="txt", text="hi")), svc)
    assert llm.calls[0]["model"] == "some-other-model"
