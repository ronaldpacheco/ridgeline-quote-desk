"""Production provider: Anthropic Messages API with structured outputs.

Install with `uv sync --extra api` and set ANTHROPIC_API_KEY. Selected by
`llm.provider: anthropic_api` in config.yaml - no stage code changes.
"""

from __future__ import annotations

import base64
import copy
import json
import mimetypes
from pathlib import Path
from typing import Any, Sequence

from .base import LLM_PROVIDERS, LLMError, LLMProvider


def _strict(schema: dict[str, Any]) -> dict[str, Any]:
    """Structured outputs require `additionalProperties: false` on every object."""
    node = copy.deepcopy(schema)

    def walk(n: Any) -> None:
        if isinstance(n, dict):
            if n.get("type") == "object" or "properties" in n:
                n.setdefault("additionalProperties", False)
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)

    walk(node)
    return node


@LLM_PROVIDERS.register("anthropic_api")
class AnthropicAPIProvider(LLMProvider):
    def __init__(self, max_tokens: int = 16000, effort: str | None = "medium", fallbacks: str | None = "default") -> None:
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise LLMError("anthropic SDK not installed: run `uv sync --extra api`") from exc
        self._anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.max_tokens = max_tokens
        self.effort = effort
        self.fallbacks = fallbacks

    def complete_json(
        self,
        *,
        model: str,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        images: Sequence[Path] = (),
    ) -> dict[str, Any]:
        content: list[dict[str, Any]] = []
        for img in images:
            media_type = mimetypes.guess_type(str(img))[0] or "image/png"
            data = base64.standard_b64encode(Path(img).read_bytes()).decode()
            content.append({"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}})
        content.append({"type": "text", "text": prompt})

        output_config: dict[str, Any] = {"format": {"type": "json_schema", "schema": _strict(schema)}}
        if self.effort:
            output_config["effort"] = self.effort
        kwargs: dict[str, Any] = dict(
            model=model,
            max_tokens=self.max_tokens,
            system=system,
            thinking={"type": "adaptive"},
            output_config=output_config,
            messages=[{"role": "user", "content": content}],
        )
        try:
            if self.fallbacks:
                response = self.client.beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"], fallbacks=self.fallbacks, **kwargs
                )
            else:
                response = self.client.messages.create(**kwargs)
        except self._anthropic.APIStatusError as exc:
            raise LLMError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except self._anthropic.APIConnectionError as exc:
            raise LLMError(f"Anthropic API connection error: {exc}") from exc

        if response.stop_reason == "refusal":
            raise LLMError(f"Model refused the request: {getattr(response, 'stop_details', None)}")
        if response.stop_reason == "max_tokens":
            raise LLMError("Model output truncated (max_tokens)")
        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise LLMError("Model returned no text block")
        return json.loads(text)
