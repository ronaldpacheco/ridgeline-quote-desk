"""Global configuration loaded from config.yaml.

All model ids and adapter choices live in the YAML file so that switching a
model version or a provider never requires a code change.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

ENV_CONFIG = "RFQ_CONFIG"


class Settings(BaseModel):
    """Typed view over config.yaml. Unknown keys are kept so adapters can read their own blocks."""

    model_config = {"extra": "allow"}

    root: Path = Field(default_factory=Path.cwd, description="Directory relative paths resolve against")
    models: dict[str, str]
    llm: dict[str, Any]
    trigger: dict[str, Any]
    data: dict[str, Any]
    vector_index: dict[str, Any]
    search: dict[str, Any]
    review: dict[str, Any]
    pricing: dict[str, Any]
    pipeline: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any]

    def model_for(self, role: str) -> str:
        try:
            return self.models[role]
        except KeyError as exc:
            raise KeyError(f"No model configured for role '{role}' in config.yaml [models]") from exc

    def adapter_options(self, section: str) -> tuple[str, dict[str, Any]]:
        """Return (adapter key, adapter options) for a section like `trigger` or `data`."""
        block = getattr(self, section)
        key = block["adapter"]
        return key, dict(block.get(key) or {})

    def path(self, value: str | os.PathLike[str]) -> Path:
        p = Path(value)
        return p if p.is_absolute() else self.root / p


def load_settings(path: str | os.PathLike[str] | None = None) -> Settings:
    """Load settings from `path`, $RFQ_CONFIG, or ./config.yaml (in that order)."""
    load_dotenv()
    cfg_path = Path(path or os.environ.get(ENV_CONFIG) or "config.yaml").resolve()
    if not cfg_path.exists():
        raise FileNotFoundError(f"Config file not found: {cfg_path}")
    raw = yaml.safe_load(cfg_path.read_text()) or {}
    raw.setdefault("root", cfg_path.parent)
    return Settings.model_validate(raw)


@lru_cache(maxsize=1)
def default_settings() -> Settings:
    return load_settings()
