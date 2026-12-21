"""EP and fault-injection tests for the claude_cli provider (Claude Code print mode).

``subprocess.run`` is replaced by a stub, so CI never starts the real CLI.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from rtp_tool.diff_parser import DiffResult
from rtp_tool.llm_prioritizer import LLMConfig, prioritize_by_llm
from rtp_tool.rule_prioritizer import PrioritizationResult

TESTS = ["tests/test_a.py::test_1", "tests/test_a.py::test_2", "tests/test_b.py::test_3"]
DIFF = DiffResult(
    changed_code_lines={"pkg/a.py": {1}},
    diff_category="code_change",
    raw_diff="--- a/pkg/a.py\n+++ b/pkg/a.py\n@@ -1 +1 @@\n-a\n+b\n",
)
RULE = PrioritizationResult(
    strategy="rule",
    ordered_tests=list(TESTS),
    candidates=TESTS[:2],
    scores={TESTS[0]: 1, TESTS[1]: 1},
)


def _completed(body, returncode: int = 0, stderr: str = "") -> SimpleNamespace:
    stdout = body if isinstance(body, str) else json.dumps(body)
    return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=returncode)


def _run(monkeypatch, fake, **cfg_kwargs):
    calls: list[dict] = []

    def stub(cmd, **kwargs):
        calls.append({"cmd": cmd, **kwargs})
        if isinstance(fake, BaseException):
            raise fake
        return fake

    monkeypatch.setattr("rtp_tool.llm_prioritizer.subprocess.run", stub)
    cfg = LLMConfig(provider="claude_cli", **cfg_kwargs)
    return prioritize_by_llm(DIFF, RULE, TESTS, config=cfg), calls


def test_ep_valid_reply_reorders_and_reports_usage_and_cost(monkeypatch):
    body = {
        "is_error": False,
        "result": '{"ordered_ids": [2, 1], "reasons": {"2": "touches line 1"}}',
        "usage": {"input_tokens": 3, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": 200,
                  "output_tokens": 40},
        "total_cost_usd": 0.0123,
    }
    res, calls = _run(monkeypatch, _completed(body), timeout_sec=12.0)
    assert res.fallback_used is False
    assert res.ordered_tests == [TESTS[1], TESTS[0], TESTS[2]]
    assert res.reasons == {TESTS[1]: "touches line 1"}
    assert (res.prompt_tokens, res.completion_tokens) == (1203, 40)
    assert res.estimated_cost_usd == 0.0123

    call = calls[0]
    assert Path(call["cmd"][0]).stem == "claude" and call["cmd"][1] == "-p"
    assert call["cmd"][call["cmd"].index("--model") + 1] == "claude-sonnet-5-5"
    assert call["cmd"][call["cmd"].index("--tools") + 1] == ""
    assert call["cmd"][call["cmd"].index("--setting-sources") + 1] == ""
    assert "--no-session-persistence" in call["cmd"]
    assert call["timeout"] == 12.0
    assert "=== GIT DIFF ===" in call["input"]
    assert "FAILED" not in call["input"]


def test_ep_fenced_json_reply_is_accepted_and_model_override_is_passed(monkeypatch):
    body = {"is_error": False, "result": '```json\n{"ordered_ids": [2]}\n```', "usage": {}}
    res, calls = _run(monkeypatch, _completed(body), model="claude-haiku-5-5", cli_path="C:/bin/claude.exe")
    assert res.fallback_used is False
    assert res.ordered_tests[0] == TESTS[1]
    assert res.estimated_cost_usd == 0.0
    assert calls[0]["cmd"][0] == "C:/bin/claude.exe"
    assert calls[0]["cmd"][calls[0]["cmd"].index("--model") + 1] == "claude-haiku-5-5"


@pytest.mark.parametrize(
    ("fake", "reason_prefix"),
    [
        (_completed({"is_error": False, "result": "Sure! Here is the ranking: 2, 1", "usage": {}}), "invalid_json"),
        (_completed({"is_error": False, "result": '{"ordered_ids": [9]}', "usage": {}}), "unknown_test_id"),
        (_completed({"is_error": True, "result": "usage limit reached"}), "claude_cli_error: usage limit reached"),
        (_completed({"is_error": False, "usage": {}}), "claude_cli_error"),
        (_completed("not json at all", returncode=1, stderr="boom"), "claude_cli_error: exit 1: boom"),
        (_completed("[1, 2]"), "claude_cli_error"),
        (subprocess.TimeoutExpired(cmd="claude", timeout=5), "timeout"),
        (FileNotFoundError("claude"), "missing_cli"),
        (PermissionError(5, "Access is denied"), "claude_cli_error: cannot start"),
    ],
)
def test_fault_injection_always_falls_back_to_rule_order(monkeypatch, fake, reason_prefix):
    res, _ = _run(monkeypatch, fake)
    assert res.fallback_used is True
    assert res.fallback_reason.startswith(reason_prefix)
    assert res.ordered_tests == TESTS
    assert res.estimated_cost_usd == 0.0


def test_fault_non_dict_usage_is_ignored_instead_of_crashing(monkeypatch):
    body = {"is_error": False, "result": '{"ordered_ids": [1]}', "usage": [1, 2]}
    res, _ = _run(monkeypatch, _completed(body))
    assert res.fallback_used is False
    assert (res.prompt_tokens, res.completion_tokens) == (0, 0)


def test_audit_log_marks_sampling_params_as_not_applied(monkeypatch, tmp_path):
    body = {"is_error": False, "result": '{"ordered_ids": [1]}', "usage": {}}
    res, _ = _run(monkeypatch, _completed(body), audit_dir=tmp_path)
    record = json.loads(Path(res.audit_log_path).read_text(encoding="utf-8"))
    assert record["params"]["temperature"] is None
    assert record["params"]["max_tokens"] is None
