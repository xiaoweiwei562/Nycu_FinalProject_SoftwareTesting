"""EP, BVA and property tests for the name-overlap baseline (no LLM)."""

from __future__ import annotations

from hypothesis import given, settings, strategies as st

from rtp_tool.diff_parser import parse_unified_diff
from rtp_tool.lexical_prioritizer import name_overlap_score, prioritize_by_lexical
from rtp_tool.rule_prioritizer import PrioritizationResult

DIFF = """diff --git a/pkg/escape.py b/pkg/escape.py
--- a/pkg/escape.py
+++ b/pkg/escape.py
@@ -10 +10 @@ def escape_string(s):
-    return encode_unicode(s)
+    return s
"""

ALL_TESTS = [
    "tests/test_a.py::test_parse_table",
    "tests/test_a.py::test_escape_string_unicode",
    "tests/test_b.py::test_dump_array",
    "tests/test_b.py::test_unrelated",
]


def _rule(candidates: list[str]) -> PrioritizationResult:
    cand_set = set(candidates)
    return PrioritizationResult(
        strategy="rule",
        ordered_tests=candidates + [t for t in ALL_TESTS if t not in cand_set],
        candidates=candidates,
        scores={t: 1 for t in candidates},
        fallback_used=not candidates,
        fallback_reason="" if candidates else "no_candidates",
    )


def test_ep_matching_name_moves_to_front():
    rule = _rule(ALL_TESTS[:3])
    res = prioritize_by_lexical(parse_unified_diff(DIFF), rule, ALL_TESTS)
    assert res.strategy == "lexical"
    assert res.fallback_used is False
    assert res.ordered_tests[0] == "tests/test_a.py::test_escape_string_unicode"
    assert res.ordered_tests[-1] == "tests/test_b.py::test_unrelated"


def test_ep_no_shared_tokens_keeps_rule_order():
    diff = parse_unified_diff(DIFF.replace("encode_unicode(s)", "zzz(s)").replace("escape", "qqq"))
    rule = _rule([ALL_TESTS[2], ALL_TESTS[0]])
    res = prioritize_by_lexical(diff, rule, ALL_TESTS)
    assert res.candidates == [ALL_TESTS[2], ALL_TESTS[0]]
    assert set(res.scores.values()) == {0}


def test_bva_zero_candidates_falls_back_to_rule_order():
    rule = _rule([])
    res = prioritize_by_lexical(parse_unified_diff(DIFF), rule, ALL_TESTS)
    assert res.fallback_used is True
    assert res.fallback_reason == "no_candidates"
    assert res.ordered_tests == ALL_TESTS
    assert res.candidates == []


def test_bva_single_candidate_stays_first():
    rule = _rule([ALL_TESTS[2]])
    res = prioritize_by_lexical(parse_unified_diff(DIFF), rule, ALL_TESTS)
    assert res.ordered_tests[0] == ALL_TESTS[2]
    assert len(res.ordered_tests) == len(ALL_TESTS)


def test_tie_break_keeps_rule_position():
    tied = ["tests/t.py::test_escape_one", "tests/t.py::test_escape_two"]
    rule = PrioritizationResult(strategy="rule", ordered_tests=tied[::-1], candidates=tied[::-1])
    res = prioritize_by_lexical(parse_unified_diff(DIFF), rule, tied)
    assert res.candidates == tied[::-1]


def test_name_overlap_score_counts_distinct_tokens():
    assert name_overlap_score("tests/t.py::test_escape_escape_string", {"escape", "string"}) == 2
    assert name_overlap_score("tests/t.py::test_other", {"escape"}) == 0


@settings(max_examples=80)
@given(
    names=st.lists(st.from_regex(r"[a-z]{3,8}(_[a-z]{3,8}){0,2}", fullmatch=True), min_size=1, max_size=15, unique=True),
    n_candidates=st.integers(min_value=0, max_value=15),
    changed=st.from_regex(r"[a-z]{3,8}(_[a-z]{3,8}){0,2}", fullmatch=True),
)
def test_prop_lexical_returns_exact_permutation(names: list[str], n_candidates: int, changed: str):
    all_tests = [f"tests/test_gen.py::test_{name}" for name in names]
    candidates = all_tests[: min(n_candidates, len(all_tests))]
    cand_set = set(candidates)
    rule = PrioritizationResult(
        strategy="rule",
        ordered_tests=candidates + [t for t in all_tests if t not in cand_set],
        candidates=candidates,
    )
    diff = parse_unified_diff(DIFF.replace("encode_unicode", changed))
    res = prioritize_by_lexical(diff, rule, all_tests)
    assert sorted(res.ordered_tests) == sorted(all_tests)
    assert set(res.ordered_tests[: len(candidates)]) == cand_set
    scores = [res.scores.get(t, 0) for t in res.candidates]
    assert scores == sorted(scores, reverse=True)
