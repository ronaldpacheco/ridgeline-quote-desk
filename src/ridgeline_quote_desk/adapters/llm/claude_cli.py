"""POC provider: shells out to `claude -p` so calls run on the Claude plan (OAuth), not per-token billing.

Auth: an existing `claude` login, or CLAUDE_CODE_OAUTH_TOKEN (from `claude setup-token`)
in the environment / .env. ANTHROPIC_API_KEY is removed from the child environment
so the CLI never silently falls back to API-key billing.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Sequence

from .base import LLM_PROVIDERS, LLMError, LLMProvider, parse_json_text

_BILLING_ENV_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


@LLM_PROVIDERS.register("claude_cli")
class ClaudeCLIProvider(LLMProvider):
    def __init__(
        self,
        binary: str = "claude",
        timeout_s: float = 600,
        max_retries: int = 1,
        effort: str | None = None,
    ) -> None:
        self.binary = binary
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.effort = effort

    def build_command(self, *, model: str, system: str, schema: dict[str, Any], with_images: bool) -> list[str]:
        cmd = [
            self.binary,
            "-p",
            "--model", model,
            "--output-format", "json",
            "--no-session-persistence",
            "--setting-sources", "",  # ignore user/project settings, hooks, CLAUDE.md-driven behaviour
            "--system-prompt", system,
            "--json-schema", json.dumps(schema),
        ]
        if self.effort:
            cmd += ["--effort", self.effort]
        # Only the Read tool (to open attached images) - never Bash/Edit/Web.
        cmd += ["--tools", "Read", "--allowedTools", "Read"] if with_images else ["--tools", ""]
        return cmd

    def complete_json(
        self,
        *,
        model: str,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        images: Sequence[Path] = (),
    ) -> dict[str, Any]:
        if shutil.which(self.binary) is None:
            raise LLMError(f"'{self.binary}' CLI not found on PATH")
        env = {k: v for k, v in os.environ.items() if k not in _BILLING_ENV_VARS}
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            # Run from an empty temp dir so the CLI loads no project CLAUDE.md and can only read what we copy in.
            with tempfile.TemporaryDirectory(prefix="rfq-llm-") as workdir:
                full_prompt = prompt
                if images:
                    names = []
                    for i, img in enumerate(images):
                        dest = Path(workdir) / f"attachment_{i}{Path(img).suffix.lower()}"
                        shutil.copyfile(img, dest)
                        names.append(str(dest))
                    full_prompt += "\n\nUse the Read tool to open these image file(s):\n" + "\n".join(names)
                cmd = self.build_command(model=model, system=system, schema=schema, with_images=bool(images))
                try:
                    proc = subprocess.run(
                        cmd, input=full_prompt, capture_output=True, text=True,
                        timeout=self.timeout_s, cwd=workdir, env=env,
                    )
                    return self.parse_output(proc.stdout, proc.stderr, proc.returncode)
                except (LLMError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
                    last_error = exc
                    if attempt < self.max_retries and not _is_permanent(exc):
                        time.sleep(2 * (attempt + 1))
                        continue
                    break
        raise LLMError(f"claude CLI call failed: {last_error}") from last_error

    @staticmethod
    def parse_output(stdout: str, stderr: str, returncode: int) -> dict[str, Any]:
        if not stdout.strip():
            raise LLMError(f"claude CLI exited {returncode} with no output: {stderr.strip()[:500]}")
        envelope = json.loads(stdout)
        if envelope.get("is_error"):
            raise LLMError(str(envelope.get("result") or envelope.get("subtype") or "unknown CLI error"))
        structured = envelope.get("structured_output")
        if isinstance(structured, dict):
            return structured
        return parse_json_text(str(envelope.get("result", "")))


def _is_permanent(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(s in msg for s in ("does not support this model", "not found on path", "invalid api key", "login"))
