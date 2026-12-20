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


def test_groq_adapter_parses_response_and_json_mode():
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
    fake_resp.status_code = 200
    fake_resp.raise_for_status.return_value = None
    fake_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "ordered_tests": ["tests/test_a.py::test_1"],
                            "reasons": {"tests/test_a.py::test_1": "direct match"},
                        }
                    )
                }
            }
        ],
        "usage": {"prompt_tokens": 90, "completion_tokens": 25},
    }
    cfg = LLMConfig(provider="groq", api_key="test-key")
    with patch("rtp_tool.llm_prioritizer.requests.post", return_value=fake_resp) as mock_post:
        res = prioritize_by_llm(diff, rule_res, ["tests/test_a.py::test_1"], config=cfg)
    assert res.fallback_used is False
    assert res.prompt_tokens == 90
    assert res.completion_tokens == 25
    sent_payload = mock_post.call_args.kwargs["json"]
    assert sent_payload["model"] == "openai/gpt-oss-120b"
    assert sent_payload["response_format"] == {"type": "json_object"}


def test_compact_prompt_mode_for_large_candidate_set():
    diff = DiffResult(changed_code_lines={"pkg/a.py": {1}}, diff_category="code_change", raw_diff="diff")
    cands = [f"tests/test_big.py::test_{i}" for i in range(50)]
    scores = {c: 1 for c in cands}
    prompt, prompt_cands = build_prompt(diff, cands, scores, config=LLMConfig(top_k_output=15))
    assert len(prompt_cands) == 50
    assert "top 15 candidate tests" in prompt
    assert "tests/test_big.py::test_49 (lines=1)" in prompt
    assert "ordered_ids" in prompt
    assert "```python" not in prompt


def test_ordered_ids_valid_and_out_of_range_fallback():
    from rtp_tool.llm_prioritizer import validate_and_parse_response

    cands = ["tests/test_a.py::test_1", "tests/test_b.py::test_2", "tests/test_c.py::test_3"]
    all_tests = cands + ["tests/test_d.py::test_4"]
    order, reasons = validate_and_parse_response(
        '{"ordered_ids": [3, 1], "reasons": {"3": "matches keyword"}}',
        allowed_candidates=cands,
        all_candidates_rule_order=cands,
        all_tests=all_tests,
    )
    assert order == [
        "tests/test_c.py::test_3",
        "tests/test_a.py::test_1",
        "tests/test_b.py::test_2",
        "tests/test_d.py::test_4",
    ]
    assert reasons == {"tests/test_c.py::test_3": "matches keyword"}

    # Out-of-range ID must raise ValueError so caller falls back to rule order.
    import pytest

    with pytest.raises(ValueError, match="unknown_test_id"):
        validate_and_parse_response(
            '{"ordered_ids": [99]}',
            allowed_candidates=cands,
            all_candidates_rule_order=cands,
            all_tests=all_tests,
        )


def test_select_prompt_candidates_promotes_lexical_matches():
    from rtp_tool.llm_prioritizer import select_prompt_candidates

    diff = DiffResult(
        changed_code_lines={"tomlkit/_utils.py": {150}},
        diff_category="code_change",
        raw_diff="diff --git a/tomlkit/_utils.py b/tomlkit/_utils.py\n+    return str_subclass_value\n",
    )
    cands = [f"tests/test_misc.py::test_generic_{i}" for i in range(150)]
    target = "tests/test_utils.py::test_dumps_str_subclass_roundtrip"
    cands.append(target)
    selected = select_prompt_candidates(diff, cands, max_count=20)
    assert len(selected) == 20
    assert target in selected


