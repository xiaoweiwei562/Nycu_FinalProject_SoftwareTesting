"""What the LLM is sent and how its reply is mapped back, including replies made up at random."""

from __future__ import annotations

import json
from pathlib import Path
import re
from unittest.mock import patch

from hypothesis import given, settings
from hypothesis import strategies as st
import pytest
import requests

from rtp_tool.diff_parser import DiffResult
from rtp_tool.lexical_prioritizer import name_overlap_score
from rtp_tool.llm_prioritizer import (
    LLMConfig,
    LLMResponse,
    _extract_diff_keywords,
    _shorten_nodeid_for_display,
    build_prompt,
    prioritize_by_llm,
    validate_and_parse_response,
)
from rtp_tool.rule_prioritizer import PrioritizationResult

CODE = DiffResult(changed_code_lines={"pkg/a.py": {1}}, diff_category="code_change", raw_diff="-a\n+b\n")


def test_number_shown_in_the_prompt_is_the_number_that_is_mapped_back():
    names = [f"tests/t.py::test_{c}" for c in "abc"]
    prompt, shown = build_prompt(CODE, names, {names[0]: 5})
    printed = {name: int(i) for i, name in re.findall(r"^(\d+)\. (\S+) \(lines=", prompt, re.MULTILINE)}
    assert printed == {name: i for i, name in enumerate(names, 1)}
    assert "(lines=5)" in prompt
    order, _ = validate_and_parse_response(json.dumps({"ordered_ids": [printed[names[1]]]}), shown, names, names)
    assert order[0] == names[1]


@pytest.mark.parametrize("ids", [[-1], [True], [1.0], ["1"], [], None, "1"])
def test_ep_replies_that_are_not_whole_numbers_are_rejected(ids):
    with pytest.raises(ValueError):
        validate_and_parse_response(json.dumps({"ordered_ids": ids}), ["a", "b"], ["a", "b"], ["a", "b"])


@settings(max_examples=200, deadline=None)
@given(ids=st.lists(st.integers(-2, 9), max_size=12), count=st.integers(1, 7), extra=st.integers(0, 4), shuffler=st.randoms())
def test_prop_any_reply_is_rejected_or_gives_every_test_exactly_once(ids, count, extra, shuffler):
    rule_order = [f"t{i}" for i in range(count)]
    shuffler.shuffle(rule_order)
    all_tests = sorted([*rule_order, *(f"x{i}" for i in range(extra))])
    legal = bool(ids) and all(1 <= i <= count for i in ids)
    try:
        order, _ = validate_and_parse_response(json.dumps({"ordered_ids": ids}), rule_order, rule_order, all_tests)
    except ValueError:
        assert not legal
        return
    assert legal
    assert sorted(order) == all_tests
    picked = list(dict.fromkeys(rule_order[i - 1] for i in ids))
    assert order[:count] == picked + [t for t in rule_order if t not in picked]


def test_keywords_come_from_changed_lines_and_leave_out_common_words():
    diff = (
        "diff --git a/pkg/escape.py b/pkg/escape.py\n@@ -1 +1 @@ def hunk_name():\n"
        "-    return encode_unicode(s)\n+    return s\n"
    )
    assert _extract_diff_keywords(diff) == {"pkg", "escape", "encode_unicode", "encode", "unicode"}
    assert name_overlap_score("tests/t.py::test_unicode_dump", _extract_diff_keywords(diff)) == 1


def test_long_changelog_does_not_push_the_code_out_of_the_prompt():
    changelog = "diff --git a/CHANGELOG.md b/CHANGELOG.md\n@@ -1,0 +1,90 @@\n" + "+note\n" * 90
    code = "diff --git a/pkg/a.py b/pkg/a.py\n@@ -1 +1 @@\n-old_value\n+new_value\n"
    diff = DiffResult(changed_code_lines={"pkg/a.py": {1}}, diff_category="code_change", raw_diff=changelog + code)
    prompt, _ = build_prompt(diff, ["t::a"], {}, config=LLMConfig(max_diff_chars=200))
    assert "+new_value" in prompt
    assert "[diff truncated]" in prompt
    # A diff that fits is left exactly as it is.
    assert (changelog + code).strip() in build_prompt(diff, ["t::a"], {})[0]


def _reply(status: int, text: str = "") -> requests.Response:
    resp = requests.Response()
    resp.status_code, resp.url, resp._content = status, "https://example.test", text.encode()
    return resp


def test_request_carries_the_key_the_prompt_and_fixed_sampling():
    good = _reply(200, json.dumps({"choices": [{"message": {"content": '{"ordered_ids": [2]}'}}]}))
    rule = PrioritizationResult(strategy="rule", ordered_tests=["t1", "t2"], candidates=["t1", "t2"])
    with patch("rtp_tool.llm_prioritizer.requests.post", return_value=good) as post:
        res = prioritize_by_llm(CODE, rule, ["t1", "t2"], config=LLMConfig(provider="groq", api_key="k", model="m"))
    assert res.ordered_tests == ["t2", "t1"]
    assert post.call_args.args == ("https://api.groq.com/openai/v1/chat/completions",)
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer k"
    sent = post.call_args.kwargs["json"]
    assert (sent["model"], sent["temperature"], sent["response_format"]) == ("m", 0.0, {"type": "json_object"})
    assert "=== GIT DIFF ===\n-a\n+b" in sent["messages"][0]["content"]


@pytest.mark.parametrize("status", [400, 413, 503])
def test_other_http_errors_are_not_retried(status: int):
    rule = PrioritizationResult(strategy="rule", ordered_tests=["t1"], candidates=["t1"])
    with patch("rtp_tool.llm_prioritizer.requests.post", return_value=_reply(status)) as post:
        res = prioritize_by_llm(CODE, rule, ["t1"], config=LLMConfig(provider="openai", api_key="k"))
    assert post.call_count == 1
    assert res.fallback_reason.startswith(f"http_error: {status}")


# ---- added after measuring the mutation score of this module (97 of 174 mutants were noticed before) ----

def test_names_are_shown_without_the_folders_above_tests():
    assert _shorten_nodeid_for_display("a/b/tests/test_x.py::test_1") == "tests/test_x.py::test_1"
    assert _shorten_nodeid_for_display("tests/tests/test_x.py::test_1") == "tests/test_x.py::test_1"


def test_first_word_of_a_changed_line_is_read_completely():
    assert _extract_diff_keywords("+alpha = 1\n-beta = 2\n") == {"alpha", "beta"}


def test_attached_source_is_exactly_the_requested_test(tmp_path: Path):
    (tmp_path / "test_x.py").write_text(
        "LIMIT = 1\n\n\ndef test_first():\n    assert 'first'\n\n\n"
        "def test_second(x):\n    y = x\n    assert 'second'\n\n\n"
        "class TestGroup:\n    def test_first(self):\n        assert 'in class'\n",
        encoding="utf-8",
    )
    prompt, _ = build_prompt(CODE, ["test_x.py::test_second[a-b]"], {}, repo_path=tmp_path)
    assert "def test_second(x):\n    y = x\n    assert 'second'\n```" in prompt
    assert "test_first" not in prompt
    in_class, _ = build_prompt(CODE, ["test_x.py::TestGroup::test_first"], {}, repo_path=tmp_path)
    assert "assert 'in class'" in in_class
    assert "assert 'first'" not in in_class


def test_a_candidate_without_a_score_is_shown_with_zero_lines():
    assert "1. t::a (lines=0)" in build_prompt(CODE, ["t::a"], {})[0]


@pytest.mark.parametrize("host", ["http://localhost:11434/v1", "http://127.0.0.1:8000/v1"])
def test_local_server_needs_no_key_and_missing_usage_counts_as_zero_tokens(host: str, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    good = _reply(200, json.dumps({"choices": [{"message": {"content": '{"ordered_ids": [1]}'}}]}))
    rule = PrioritizationResult(strategy="rule", ordered_tests=["t1"], candidates=["t1"])
    with patch("rtp_tool.llm_prioritizer.requests.post", return_value=good) as post:
        local = prioritize_by_llm(CODE, rule, ["t1"], config=LLMConfig(provider="openai", base_url=host))
        remote = prioritize_by_llm(CODE, rule, ["t1"], config=LLMConfig(provider="openai", base_url="https://api.example/v1"))
    assert (local.fallback_used, local.prompt_tokens, local.completion_tokens) == (False, 0, 0)
    assert "Authorization" not in post.call_args.kwargs["headers"]
    assert post.call_count == 1
    assert remote.fallback_used is True


def test_mock_provider_needs_a_function_and_a_function_replaces_any_provider(tmp_path: Path):
    rule = PrioritizationResult(strategy="rule", ordered_tests=["t1", "t2"], candidates=["t1", "t2"])
    assert prioritize_by_llm(CODE, rule, ["t1", "t2"], config=LLMConfig(provider="mock")).fallback_used is True
    config = LLMConfig(provider="groq", api_key="k", audit_dir=tmp_path / "new" / "folder")
    res = prioritize_by_llm(CODE, rule, ["t1", "t2"], config=config, mock_fn=lambda _: LLMResponse('{"ordered_ids": [2]}'))
    assert res.ordered_tests == ["t2", "t1"]
    log = json.loads(Path(res.audit_log_path).read_text(encoding="utf-8"))
    assert (log["prompt_tokens"], log["completion_tokens"], log["fallback_used"]) == (0, 0, False)
