import json
import subprocess

import pytest

from ridgeline_quote_desk.adapters.llm import LLMError
from ridgeline_quote_desk.adapters.llm.claude_cli import ClaudeCLIProvider


def test_command_disables_tools_and_settings():
    cmd = ClaudeCLIProvider(effort="medium").build_command(
        model="claude-opus-5-5", system="sys", schema={"type": "object"}, with_images=False)
    assert cmd[:2] == ["claude", "-p"]
    assert cmd[cmd.index("--model") + 1] == "claude-opus-5-5"
    assert cmd[cmd.index("--tools") + 1] == "" and cmd[cmd.index("--setting-sources") + 1] == ""
    assert json.loads(cmd[cmd.index("--json-schema") + 1]) == {"type": "object"}
    assert cmd[cmd.index("--effort") + 1] == "medium"
    img_cmd = ClaudeCLIProvider().build_command(model="m", system="s", schema={}, with_images=True)
    assert img_cmd[img_cmd.index("--tools") + 1] == "Read"


def test_parse_output_variants():
    ok = json.dumps({"is_error": False, "result": "{}", "structured_output": {"a": 1}})
    assert ClaudeCLIProvider.parse_output(ok, "", 0) == {"a": 1}
    fenced = json.dumps({"is_error": False, "result": "```json\n{\"b\": 2}\n```"})
    assert ClaudeCLIProvider.parse_output(fenced, "", 0) == {"b": 2}
    err = json.dumps({"is_error": True, "result": "API Error: 400 does not support this model"})
    with pytest.raises(LLMError, match="does not support"):
        ClaudeCLIProvider.parse_output(err, "", 1)
    with pytest.raises(LLMError, match="no output"):
        ClaudeCLIProvider.parse_output("", "boom", 1)


def test_complete_json_runs_cli_without_api_key(monkeypatch, tmp_path):
    seen = {}

    def fake_run(cmd, input, capture_output, text, timeout, cwd, env):
        seen.update(cmd=cmd, input=input, cwd=cwd, env=env)
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"is_error": False, "structured_output": {"ok": True}}), "")

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setattr("shutil.which", lambda b: "/usr/bin/claude")
    monkeypatch.setattr(subprocess, "run", fake_run)
    img = tmp_path / "note.png"
    img.write_bytes(b"\x89PNG....")
    out = ClaudeCLIProvider().complete_json(model="m", system="s", prompt="hello", schema={}, images=[img])
    assert out == {"ok": True}
    assert "ANTHROPIC_API_KEY" not in seen["env"]  # plan OAuth only, never API billing
    assert seen["input"].startswith("hello") and "attachment_0.png" in seen["input"]
    assert seen["cwd"] != str(tmp_path)  # isolated temp working dir


def test_permanent_errors_are_not_retried(monkeypatch):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(1)
        return subprocess.CompletedProcess(cmd, 1, json.dumps({"is_error": True, "result": "does not support this model"}), "")

    monkeypatch.setattr("shutil.which", lambda b: "/usr/bin/claude")
    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(LLMError):
        ClaudeCLIProvider(max_retries=3).complete_json(model="m", system="s", prompt="p", schema={})
    assert len(calls) == 1
