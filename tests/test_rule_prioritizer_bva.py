"""EP and BVA tests for rtp_tool.rule_prioritizer."""

from rtp_tool.coverage_mapper import CoverageMap
from rtp_tool.diff_parser import DiffResult
from rtp_tool.rule_prioritizer import prioritize_by_rule


ALL_TESTS = [
    "tests/test_a.py::test_1",
    "tests/test_a.py::test_2",
    "tests/test_b.py::test_3",
    "tests/test_b.py::test_4",
]


def test_fallback_when_coverage_map_missing():
    diff = DiffResult(
        changed_code_lines={"pkg/a.py": {1, 2}},
        diff_category="code_change",
    )
    res = prioritize_by_rule(diff, None, ALL_TESTS)
    assert res.fallback_used is True
    assert res.fallback_reason == "missing_coverage_map"
    assert res.ordered_tests == ALL_TESTS
    assert res.candidates == []


def test_fallback_when_non_code_only():
    diff = DiffResult(changed_non_code_files=["README.md"], diff_category="non_code_only")
    cov = CoverageMap(test_to_lines={"tests/test_a.py::test_1": {"pkg/a.py": [1]}})
    res = prioritize_by_rule(diff, cov, ALL_TESTS)
    assert res.fallback_used is True
    assert res.fallback_reason == "non_code_only"
    assert res.ordered_tests == ALL_TESTS


def test_bva_zero_candidates():
    diff = DiffResult(changed_code_lines={"pkg/a.py": {99}}, diff_category="code_change")
    cov = CoverageMap(
        test_to_lines={
            "tests/test_a.py::test_1": {"pkg/a.py": [1, 2]},
            "tests/test_b.py::test_3": {"pkg/b.py": [5]},
        }
    )
    res = prioritize_by_rule(diff, cov, ALL_TESTS)
    assert res.fallback_used is True
    assert res.fallback_reason == "no_candidates"
    assert res.candidates == []
    assert res.ordered_tests == ALL_TESTS


def test_bva_single_candidate_moves_to_front():
    diff = DiffResult(changed_code_lines={"pkg/b.py": {12}}, diff_category="code_change")
    cov = CoverageMap(
        test_to_lines={
            "tests/test_a.py::test_1": {"pkg/a.py": [1]},
            "tests/test_b.py::test_4": {"pkg/b.py": [10, 12, 15]},
        }
    )
    res = prioritize_by_rule(diff, cov, ALL_TESTS)
    assert res.fallback_used is False
    assert res.candidates == ["tests/test_b.py::test_4"]
    assert res.ordered_tests == [
        "tests/test_b.py::test_4",
        "tests/test_a.py::test_1",
        "tests/test_a.py::test_2",
        "tests/test_b.py::test_3",
    ]
    assert res.scores == {"tests/test_b.py::test_4": 1}


def test_multiple_candidates_descending_overlap_and_stable_tiebreak():
    diff = DiffResult(
        changed_code_lines={"pkg/a.py": {1, 2, 3}, "pkg/b.py": {10}},
        diff_category="code_change",
    )
    cov = CoverageMap(
        test_to_lines={
            "tests/test_a.py::test_1": {"pkg/a.py": [1]},  # score 1
            "tests/test_a.py::test_2": {"pkg/a.py": [1, 2, 3]},  # score 3
            "tests/test_b.py::test_3": {"pkg/a.py": [2, 3], "pkg/b.py": [10]},  # score 3 (tie)
            "tests/test_b.py::test_4": {"pkg/c.py": [1]},  # score 0
        }
    )
    res = prioritize_by_rule(diff, cov, ALL_TESTS)
    assert res.fallback_used is False
    assert res.candidates == [
        "tests/test_a.py::test_2",  # score 3, earlier original index
        "tests/test_b.py::test_3",  # score 3, later original index
        "tests/test_a.py::test_1",  # score 1
    ]
    assert res.ordered_tests[-1] == "tests/test_b.py::test_4"
    assert res.scores["tests/test_a.py::test_2"] == 3
    assert res.scores["tests/test_b.py::test_3"] == 3
