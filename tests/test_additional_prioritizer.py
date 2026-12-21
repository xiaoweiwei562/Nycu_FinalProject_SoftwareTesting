"""Tests for the additional-coverage baseline (rule order, ties broken by lines not covered yet)."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from rtp_tool.additional_prioritizer import prioritize_by_additional
from rtp_tool.coverage_mapper import CoverageMap
from rtp_tool.rule_prioritizer import PrioritizationResult


def _rule(scores: dict[str, int], others: list[str] | None = None) -> PrioritizationResult:
    candidates = sorted(scores, key=lambda t: -scores[t])
    return PrioritizationResult(
        strategy="rule", ordered_tests=candidates + (others or []), candidates=candidates, scores=scores
    )


def _cov(lines: dict[str, list[int]]) -> CoverageMap:
    return CoverageMap(test_to_lines={t: {"m.py": v} for t, v in lines.items()})


def test_ep_ties_prefer_the_test_that_adds_most_new_lines():
    rule = _rule({"a": 1, "b": 1, "c": 1}, others=["z"])
    cov = _cov({"a": [1, 2], "b": [1, 2, 3, 4], "c": [1, 9]})
    res = prioritize_by_additional(rule, cov, ["z", "a", "b", "c"])
    # b covers most; then c adds line 9 while a adds nothing.
    assert res.ordered_tests == ["b", "c", "a", "z"]
    assert res.reasons["b"] == "covers 1 changed line(s), adds 4 line(s) not covered yet"
    assert res.reasons["c"] == "covers 1 changed line(s), adds 1 line(s) not covered yet"
    assert res.fallback_used is False


def test_ep_rule_score_still_comes_first():
    rule = _rule({"few_lines": 2, "many_lines": 1})
    res = prioritize_by_additional(rule, _cov({"few_lines": [1], "many_lines": [1, 2, 3]}), ["many_lines", "few_lines"])
    assert res.ordered_tests == ["few_lines", "many_lines"]


def test_a_new_round_starts_when_everything_is_covered():
    # After "all", nothing adds lines: a new round picks "two" (2 lines) before "one" (1 line).
    rule = _rule({"one": 1, "two": 1, "all": 1})
    cov = _cov({"one": [1], "two": [1, 2], "all": [1, 2, 3]})
    assert prioritize_by_additional(rule, cov, ["one", "two", "all"]).ordered_tests == ["all", "two", "one"]


def test_bva_no_candidates_missing_map_and_tests_without_lines():
    empty = PrioritizationResult(strategy="rule", ordered_tests=["a", "b"], fallback_reason="no_change")
    res = prioritize_by_additional(empty, _cov({}), ["a", "b"])
    assert (res.ordered_tests, res.fallback_used, res.fallback_reason) == (["a", "b"], True, "no_change")
    assert prioritize_by_additional(_rule({"a": 1}), None, ["a"]).fallback_reason == "no_candidates"
    # Candidates that are missing from the map keep the rule order.
    assert prioritize_by_additional(_rule({"a": 1, "b": 1}), _cov({}), ["a", "b"]).ordered_tests == ["a", "b"]


@settings(max_examples=60, deadline=None)
@given(st.dictionaries(st.sampled_from("abcdefgh"), st.tuples(st.integers(1, 3), st.sets(st.integers(1, 12))), min_size=1))
def test_prop_result_is_a_permutation_that_keeps_the_rule_groups(tests):
    rule = _rule({t: score for t, (score, _) in tests.items()}, others=["y", "z"])
    res = prioritize_by_additional(rule, _cov({t: sorted(lines) for t, (_, lines) in tests.items()}), ["y", "z", *tests])
    assert sorted(res.ordered_tests) == sorted([*tests, "y", "z"])
    assert res.ordered_tests[-2:] == ["y", "z"]
    scores = [rule.scores[t] for t in res.candidates]
    assert scores == sorted(scores, reverse=True)
