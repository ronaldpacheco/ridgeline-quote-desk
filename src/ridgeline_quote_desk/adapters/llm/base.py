"""LLM provider adapters.

Stages never call a vendor SDK or CLI directly; they call `complete_json` on
whatever provider config.yaml selects. The POC uses the `claude` CLI (plan
OAuth, no per-token billing); production swaps in the Anthropic API adapter.
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Sequence

from ...registry import Registry


class LLMError(RuntimeError):
    pass


class LLMProvider(ABC):
    @abstractmethod
    def complete_json(
        self,
        *,
        model: str,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        images: Sequence[Path] = (),
    ) -> dict[str, Any]:
        """Run one model call and return a JSON object that conforms to `schema`."""


LLM_PROVIDERS: Registry[LLMProvider] = Registry("llm")

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def parse_json_text(text: str) -> dict[str, Any]:
    """Parse a JSON object out of model text, tolerating code fences and leading prose."""
    cleaned = _FENCE.sub("", text.strip()).strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise LLMError(f"Model did not return JSON: {text[:300]!r}") from None
        data = json.loads(cleaned[start : end + 1])
    if not isinstance(data, dict):
        raise LLMError("Model returned JSON that is not an object")
    return data
