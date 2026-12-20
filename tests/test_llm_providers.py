"""Additional unit tests covering LLM provider HTTP adapters and class test snippet extraction."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from rtp_tool.diff_parser import DiffResult
from rtp_tool.llm_prioritizer import LLMConfig, build_prompt, prioritize_by_llm
from rtp_tool.rule_prioritizer import PrioritizationResult


def test_gemini_adapter_parses_response_and_usage():
    diff = DiffResult(
        changed_code_lines={"pkg/a.py": {1}},
        diff_category="code_change",
        raw_diff="--- a/pkg/a.py\n+++ b/pkg/a.py\n@@ -1 +1 @@\n-a\n+b\n",
    )
    rule_res = PrioritizationResult(
        strategy="rule",
        ordered_tests=["tests/test_a.py::test_1"],
        candidates=["tests/test_a.py::test_1"],
        scores={"tests/test_a.py::test_1": 1},
    )
    fake_resp = MagicMock()
    fake_resp.raise_for_status.return_value = None
    fake_resp.json.return_value = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": json.dumps(
                                {
                                    "ordered_tests": ["tests/test_a.py::test_1"],
                                    "reasons": {"tests/test_a.py::test_1": "covers line 1"},
                                }
                            )
                        }
                    ]
                }
            }
        ],
        "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 30},
    }
    cfg = LLMConfig(provider="gemini", api_key="test-key")
    with patch("rtp_tool.llm_prioritizer.requests.post", return_value=fake_resp):
        res = prioritize_by_llm(diff, rule_res, ["tests/test_a.py::test_1"], config=cfg)
    assert res.fallback_used is False
    assert res.prompt_tokens == 120
    assert res.completion_tokens == 30


def test_deepseek_adapter_parses_response_and_usage():
    diff = DiffResult(
        changed_code_lines={"pkg/a.py": {1}},
        diff_category="code_change",
        raw_diff="--- a/pkg/a.py\n+++ b/pkg/a.py\n@@ -1 +1 @@\n-a\n+b\n",
    )
    rule_res = PrioritizationResult(
        strategy="rule",
        ordered_tests=["tests/test_a.py::test_1"],
        candidates=["tests/test_a.py::test_1"],
        scores={"tests/test_a.py::test_1": 1},
    )
    fake_resp = MagicMock()
    fake_resp.raise_for_status.return_value = None
    fake_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "ordered_tests": ["tests/test_a.py::test_1"],
                            "reasons": {"tests/test_a.py::test_1": "relevant"},
                        }
                    )
                }
            }
        ],
        "usage": {"prompt_tokens": 80, "completion_tokens": 20},
    }
    cfg = LLMConfig(provider="deepseek", api_key="test-key")
    with patch("rtp_tool.llm_prioritizer.requests.post", return_value=fake_resp):
        res = prioritize_by_llm(diff, rule_res, ["tests/test_a.py::test_1"], config=cfg)
    assert res.fallback_used is False
    assert res.prompt_tokens == 80
    assert res.completion_tokens == 20


def test_prompt_extracts_class_method_snippet(tmp_path: Path):
    tf = tmp_path / "tests" / "test_cls.py"
    tf.parent.mkdir(parents=True)
    tf.write_text(
        "class TestMath:\n"
        "    def test_add(self):\n"
        "        assert 2 + 2 == 4\n",
        encoding="utf-8",
    )
    diff = DiffResult(changed_code_lines={"pkg/a.py": {1}}, diff_category="code_change", raw_diff="diff")
    prompt, _ = build_prompt(
        diff,
        ["tests/test_cls.py::TestMath::test_add"],
        {"tests/test_cls.py::TestMath::test_add": 1},
        repo_path=tmp_path,
    )
    assert "assert 2 + 2 == 4" in prompt


def test_missing_api_key_falls_back_gracefully(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    diff = DiffResult(changed_code_lines={"pkg/a.py": {1}}, diff_category="code_change", raw_diff="diff")
    rule_res = PrioritizationResult(
        strategy="rule",
        ordered_tests=["tests/test_a.py::test_1"],
        candidates=["tests/test_a.py::test_1"],
        scores={"tests/test_a.py::test_1": 1},
    )
    res = prioritize_by_llm(diff, rule_res, ["tests/test_a.py::test_1"], config=LLMConfig(provider="gemini"))
    assert res.fallback_used is True
    assert "missing_api_key" in res.fallback_reason


def test_unsupported_provider_falls_back():
    diff = DiffResult(changed_code_lines={"pkg/a.py": {1}}, diff_category="code_change", raw_diff="diff")
    rule_res = PrioritizationResult(
        strategy="rule",
        ordered_tests=["tests/test_a.py::test_1"],
        candidates=["tests/test_a.py::test_1"],
        scores={"tests/test_a.py::test_1": 1},
    )
    res = prioritize_by_llm(diff, rule_res, ["tests/test_a.py::test_1"], config=LLMConfig(provider="unknown_xyz"))
    assert res.fallback_used is True
    assert "unsupported_provider" in res.fallback_reason
