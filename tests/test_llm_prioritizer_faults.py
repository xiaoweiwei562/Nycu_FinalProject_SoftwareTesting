"""Fault-injection and validation tests for rtp_tool.llm_prioritizer."""

import json
from pathlib import Path
from unittest.mock import patch

import requests

from rtp_tool.diff_parser import DiffResult
from rtp_tool.llm_prioritizer import (
    LLMConfig,
    LLMResponse,
    build_prompt,
    estimate_cost_usd,
    prioritize_by_llm,
)
from rtp_tool.rule_prioritizer import PrioritizationResult


ALL_TESTS = [
    "tests/test_a.py::test_1",
    "tests/test_a.py::test_2",
    "tests/test_b.py::test_3",
    "tests/test_b.py::test_4",
]

CANDIDATES = [
    "tests/test_a.py::test_1",
    "tests/test_a.py::test_2",
    "tests/test_b.py::test_3",
]


def _make_inputs():
    diff = DiffResult(
        changed_code_lines={"pkg/a.py": {5}},
        diff_category="code_change",
        raw_diff="--- a/pkg/a.py\n+++ b/pkg/a.py\n@@ -5 +5 @@\n-old\n+new\n",
    )
    rule_res = PrioritizationResult(
        strategy="rule",
        ordered_tests=list(ALL_TESTS),
        candidates=list(CANDIDATES),
        scores={c: 1 for c in CANDIDATES},
    )
    return diff, rule_res


def test_valid_json_reorders_and_writes_audit_log(tmp_path: Path):
    diff, rule_res = _make_inputs()
    cfg = LLMConfig(provider="mock", audit_dir=tmp_path / "audit")

    def mock_fn(prompt: str) -> LLMResponse:
        assert "tests/test_b.py::test_3" in prompt
        assert "FAILED" not in prompt
        payload = {
            "ordered_tests": [
                "tests/test_b.py::test_3",
                "tests/test_a.py::test_1",
                "tests/test_a.py::test_2",
            ],
            "reasons": {"tests/test_b.py::test_3": "directly asserts changed behavior"},
        }
        return LLMResponse(text=json.dumps(payload), prompt_tokens=100, completion_tokens=50)

    res = prioritize_by_llm(diff, rule_res, ALL_TESTS, config=cfg, mock_fn=mock_fn)
    assert res.fallback_used is False
    assert res.ordered_tests[:3] == [
        "tests/test_b.py::test_3",
        "tests/test_a.py::test_1",
        "tests/test_a.py::test_2",
    ]
    assert res.ordered_tests[3] == "tests/test_b.py::test_4"
    assert res.reasons["tests/test_b.py::test_3"] == "directly asserts changed behavior"
    assert res.prompt_tokens == 100
    assert res.completion_tokens == 50
    assert res.audit_log_path is not None
    log_data = json.loads(Path(res.audit_log_path).read_text(encoding="utf-8"))
    assert log_data["fallback_used"] is False
    assert log_data["model"] == "mock-model"


def test_markdown_fenced_json_and_partial_list_completion():
    diff, rule_res = _make_inputs()
    cfg = LLMConfig(provider="mock")

    def mock_fn(_: str) -> str:
        return (
            "```json\n"
            '{"ordered_tests": ["tests/test_b.py::test_3"], '
            '"reasons": {"tests/test_b.py::test_3": "most relevant"}}\n'
            "```"
        )

    res = prioritize_by_llm(diff, rule_res, ALL_TESTS, config=cfg, mock_fn=mock_fn)
    assert res.fallback_used is False
    assert res.ordered_tests == [
        "tests/test_b.py::test_3",
        "tests/test_a.py::test_1",
        "tests/test_a.py::test_2",
        "tests/test_b.py::test_4",
    ]


def test_fault_malformed_json_falls_back_to_rule():
    diff, rule_res = _make_inputs()
    cfg = LLMConfig(provider="mock")
    res = prioritize_by_llm(
        diff, rule_res, ALL_TESTS, config=cfg, mock_fn=lambda _: "{not valid json"
    )
    assert res.fallback_used is True
    assert "invalid_json" in res.fallback_reason
    assert res.ordered_tests == rule_res.ordered_tests


def test_fault_hallucinated_test_name_falls_back_to_rule():
    diff, rule_res = _make_inputs()
    cfg = LLMConfig(provider="mock")
    bad = json.dumps({"ordered_tests": ["tests/test_fake.py::test_ghost"]})
    res = prioritize_by_llm(diff, rule_res, ALL_TESTS, config=cfg, mock_fn=lambda _: bad)
    assert res.fallback_used is True
    assert "unknown_test_names" in res.fallback_reason
    assert res.ordered_tests == rule_res.ordered_tests


def test_fault_empty_ordered_tests_falls_back_to_rule():
    diff, rule_res = _make_inputs()
    cfg = LLMConfig(provider="mock")
    bad = json.dumps({"ordered_tests": []})
    res = prioritize_by_llm(diff, rule_res, ALL_TESTS, config=cfg, mock_fn=lambda _: bad)
    assert res.fallback_used is True
    assert "invalid_format" in res.fallback_reason


def test_fault_timeout_falls_back_to_rule():
    diff, rule_res = _make_inputs()
    cfg = LLMConfig(provider="gemini", api_key="dummy-key", timeout_sec=0.5)
    with patch("rtp_tool.llm_prioritizer.requests.post", side_effect=requests.Timeout("timed out")):
        res = prioritize_by_llm(diff, rule_res, ALL_TESTS, config=cfg)
    assert res.fallback_used is True
    assert "timeout" in res.fallback_reason
    assert res.ordered_tests == rule_res.ordered_tests


def test_fault_http_error_falls_back_to_rule():
    diff, rule_res = _make_inputs()
    cfg = LLMConfig(provider="deepseek", api_key="dummy-key")
    with patch(
        "rtp_tool.llm_prioritizer.requests.post",
        side_effect=requests.ConnectionError("503 service unavailable"),
    ):
        res = prioritize_by_llm(diff, rule_res, ALL_TESTS, config=cfg)
    assert res.fallback_used is True
    assert "http_error" in res.fallback_reason


def test_no_candidates_skips_llm_call():
    diff = DiffResult(changed_non_code_files=["README.md"], diff_category="non_code_only")
    rule_res = PrioritizationResult(
        strategy="rule",
        ordered_tests=list(ALL_TESTS),
        candidates=[],
        fallback_used=True,
        fallback_reason="non_code_only",
    )
    called = False

    def spy(_: str) -> str:
        nonlocal called
        called = True
        return "{}"

    res = prioritize_by_llm(diff, rule_res, ALL_TESTS, config=LLMConfig(provider="mock"), mock_fn=spy)
    assert called is False
    assert res.fallback_used is True
    assert res.fallback_reason == "non_code_only"


def test_prompt_extracts_test_snippet_and_truncates_diff(tmp_path: Path):
    test_file = tmp_path / "tests" / "test_a.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("def test_1():\n    assert 1 + 1 == 2\n", encoding="utf-8")
    diff = DiffResult(
        changed_code_lines={"pkg/a.py": {1}},
        diff_category="code_change",
        raw_diff="x" * 200,
    )
    prompt, prompt_cands = build_prompt(
        diff,
        ["tests/test_a.py::test_1"],
        {"tests/test_a.py::test_1": 1},
        repo_path=tmp_path,
        config=LLMConfig(max_diff_chars=50),
    )
    assert prompt_cands == ["tests/test_a.py::test_1"]
    assert "[diff truncated]" in prompt
    assert "assert 1 + 1 == 2" in prompt


def test_estimate_cost_usd():
    assert estimate_cost_usd("deepseek-chat", 1_000_000, 1_000_000) == 1.37
    assert estimate_cost_usd("mock-model", 500, 500) == 0.0
