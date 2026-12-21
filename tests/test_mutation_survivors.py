"""Tests added after running rtp_tool.mutation on rtp-tool itself.

Each test targets a mutant that survived the earlier suite even though the
mutated line was already covered (see benchmarks/self_mutation_score.py).
"""

from __future__ import annotations

from pathlib import Path
import subprocess

import pytest

from rtp_tool.coverage_mapper import CoverageMap
from rtp_tool.diff_parser import DiffResult, get_git_diff, parse_unified_diff
from rtp_tool.hybrid_prioritizer import prioritize_by_rrf
from rtp_tool.lexical_prioritizer import prioritize_by_lexical
from rtp_tool.metrics import aggregate_runs, compute_apfd, compute_metrics
from rtp_tool.mutation import apply_mutant, generate_mutants
from rtp_tool.pytest_runner import ExecutionResult, TestRecord
from rtp_tool.rule_prioritizer import PrioritizationResult, prioritize_by_rule


def _execution(outcomes: list[str]) -> ExecutionResult:
    return ExecutionResult(
        records=[
            TestRecord(rank=i + 1, nodeid=f"t{i + 1}", outcome=o, elapsed_sec=0.1 * (i + 1))
            for i, o in enumerate(outcomes)
        ]
    )


# ---- metrics: the old data had failures at ranks 2 and 6, which is symmetric around the top-5 cut ----

def test_top5_ratio_is_not_symmetric_around_rank_five():
    # failures at ranks 1, 5, 6 -> two of three are inside the top 5
    m = compute_metrics(_execution(["failed", "passed", "passed", "passed", "failed", "failed"]), candidates=["t1"])
    assert m.top5_fault_ratio == 0.666667
    assert m.missed_failures_in_candidates == 2


def test_top5_ratio_with_single_failure():
    m = compute_metrics(_execution(["passed", "failed", "passed"]), candidates=["t2"])
    assert m.total_failures == 1
    assert m.top5_fault_ratio == 1.0
    assert m.missed_failures_in_candidates == 0


def test_apfd_and_summary_round_to_six_decimals():
    # 1 - 7/21 + 1/14 = 0.738095238...
    assert compute_apfd([1, 2, 4], 7) == 0.738095
    runs = [
        compute_metrics(_execution(["passed", "failed", "passed", "passed", "passed", "passed", "passed"]), ["t2"]),
    ]
    runs[0].time_to_first_failure_sec = 0.12345678
    summary = aggregate_runs(runs).time_to_first_failure_sec
    assert (summary.median, summary.min, summary.max) == (0.123457, 0.123457, 0.123457)


# ---- rule / lexical / rrf: latency is a small elapsed time, token counters start at zero ----

def test_result_defaults_and_latency_are_sane():
    assert PrioritizationResult(strategy="rule", ordered_tests=[]).prompt_tokens == 0
    assert PrioritizationResult(strategy="rule", ordered_tests=[]).completion_tokens == 0

    tests = ["tests/t.py::test_a", "tests/t.py::test_b"]
    code = DiffResult(changed_code_lines={"pkg/a.py": {1}}, diff_category="code_change")
    cov = CoverageMap(test_to_lines={tests[1]: {"pkg/a.py": [1]}})
    results = [
        prioritize_by_rule(code, None, tests),
        prioritize_by_rule(DiffResult(diff_category="no_change"), cov, tests),
        prioritize_by_rule(DiffResult(changed_code_lines={"pkg/a.py": {9}}, diff_category="code_change"), cov, tests),
        prioritize_by_rule(code, cov, tests),
    ]
    rule = results[-1]
    empty = PrioritizationResult(strategy="rule", ordered_tests=tests)
    llm = PrioritizationResult(strategy="llm", ordered_tests=rule.ordered_tests, candidates=rule.candidates)
    results += [
        prioritize_by_lexical(code, rule, tests),
        prioritize_by_lexical(code, empty, tests),
        prioritize_by_rrf(rule, llm, tests),
        prioritize_by_rrf(empty, llm, tests),
    ]
    for res in results:
        assert 0.0 <= res.latency_sec < 1.0, res.strategy


def test_lexical_fallback_reason_default_and_passthrough():
    tests = ["tests/t.py::test_a"]
    diff = DiffResult(changed_code_lines={"pkg/a.py": {1}}, diff_category="code_change")
    no_reason = PrioritizationResult(strategy="rule", ordered_tests=tests)
    assert prioritize_by_lexical(diff, no_reason, tests).fallback_reason == "no_candidates"
    with_reason = PrioritizationResult(strategy="rule", ordered_tests=tests, fallback_reason="missing_coverage_map")
    assert prioritize_by_lexical(diff, with_reason, tests).fallback_reason == "missing_coverage_map"


def test_rrf_scores_match_the_formula_exactly():
    tests = ["t1", "t2", "t3", "t4"]
    rule = PrioritizationResult(strategy="rule", ordered_tests=tests, candidates=["t1", "t2", "t3"])
    # The LLM ranks t2 first and never mentions t3, so t3 gets the default rank len(all_tests) + 1 = 5.
    llm = PrioritizationResult(strategy="llm", ordered_tests=["t2", "t1"], candidates=["t1", "t2", "t3"])
    res = prioritize_by_rrf(rule, llm, tests)
    assert res.scores == {
        "t1": round(1 / 61 + 1 / 62, 6),
        "t2": round(1 / 62 + 1 / 61, 6),
        "t3": round(1 / 63 + 1 / 65, 6),
    }
    assert res.scores["t1"] == 0.032522
    assert res.ordered_tests == ["t1", "t2", "t3", "t4"]


# ---- diff_parser: empty input, new files, renames and hunk headers without counts ----

def test_parse_handles_none_and_keeps_whitespace_raw_diff():
    assert parse_unified_diff(None).raw_diff == ""
    assert parse_unified_diff(None).diff_category == "no_change"
    blank = parse_unified_diff("  \n")
    assert (blank.diff_category, blank.raw_diff) == ("no_change", "  \n")


def test_parse_new_file_uses_new_path_and_rename_uses_old_path():
    new_file = "diff --git a/pkg/new.py b/pkg/new.py\n--- /dev/null\n+++ b/pkg/new.py\n@@ -0,0 +1,2 @@\n+x = 1\n+y = 2\n"
    assert parse_unified_diff(new_file).changed_code_lines == {"pkg/new.py": {1}}
    renamed = "diff --git a/pkg/old.py b/pkg/new.py\n--- a/pkg/old.py\n+++ b/pkg/new.py\n@@ -3 +3 @@\n-a\n+b\n"
    assert parse_unified_diff(renamed).changed_code_lines == {"pkg/old.py": {3}}


def test_parse_pure_insertion_of_one_line_and_pure_deletion():
    one_line = "diff --git a/pkg/a.py b/pkg/a.py\n--- a/pkg/a.py\n+++ b/pkg/a.py\n@@ -7,0 +8 @@\n+x = 1\n"
    assert parse_unified_diff(one_line).changed_code_lines == {"pkg/a.py": {7}}
    empty_side = "diff --git a/pkg/a.py b/pkg/a.py\n--- a/pkg/a.py\n+++ b/pkg/a.py\n@@ -7,0 +8,0 @@\n"
    assert parse_unified_diff(empty_side).diff_category == "no_change"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)


def test_get_git_diff_working_tree_base_ref_and_two_refs(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "b.py").write_text("y = 1\n", encoding="utf-8")
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "one")
    (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
    _git(repo, "commit", "-am", "two")
    (repo / "b.py").write_text("y = 2\n", encoding="utf-8")

    working = get_git_diff(repo)
    assert isinstance(working, str)
    assert parse_unified_diff(working).changed_code_files == ["b.py"]
    assert parse_unified_diff(get_git_diff(repo, base_ref="HEAD~1")).changed_code_files == ["a.py", "b.py"]
    assert parse_unified_diff(get_git_diff(repo, base_ref="HEAD~1", target_ref="HEAD")).changed_code_files == ["a.py"]
    assert get_git_diff(repo, pathspecs=["a.py"]) == ""
    with pytest.raises(subprocess.CalledProcessError):
        get_git_diff(repo, base_ref="no-such-ref")


# ---- mutation: `not(x)` has no space to anchor on, and line 1 is a valid target ----

def test_not_without_space_is_skipped_and_first_line_can_be_mutated():
    assert [m.operator for m in generate_mutants("def f(x):\n    return not(x)\n", "pkg/m.py")] == []
    source = "x = 1 + 2\n"
    arith = next(m for m in generate_mutants(source, "pkg/m.py") if m.operator == "ARITH")
    assert arith.lineno == 1
    assert apply_mutant(source, arith) == "x = 1 - 2\n"
