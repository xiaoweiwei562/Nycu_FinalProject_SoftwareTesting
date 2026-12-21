"""Boundary value tests: every limit is checked at the limit itself and one step beyond it.

Added after ``benchmarks/self_mutation_score.py --boundary`` showed that the earlier suite
used values far away from the limits (for example 151 candidates for a limit of 20), so
changing ``<=`` to ``<`` in the tool went unnoticed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rtp_tool.diff_parser import DiffResult
from rtp_tool.llm_prioritizer import (
    LLMConfig,
    _extract_diff_keywords,
    _shorten_nodeid_for_display,
    build_prompt,
    select_prompt_candidates,
    validate_and_parse_response,
)
from rtp_tool.metrics import compute_apfd, compute_metrics
from rtp_tool.mutation import Mutant, apply_mutant
from rtp_tool.pytest_runner import ExecutionResult, TestRecord

DIFF = DiffResult(
    changed_code_lines={"pkg/a.py": {1}},
    diff_category="code_change",
    raw_diff="diff --git a/pkg/a.py b/pkg/a.py\n@@ -1 +1 @@\n-old_target\n+new_target\n",
)


def _names(count: int) -> list[str]:
    """Generic names, except the last one, which matches the diff and would be moved up if names were compared."""
    return [f"tests/test_x.py::test_generic_{i}" for i in range(count - 1)] + ["tests/test_x.py::test_new_target"]


@pytest.mark.parametrize("count", [119, 120])
def test_up_to_120_candidates_are_all_sent_in_rule_order(count: int):
    names = _names(count)
    assert select_prompt_candidates(DIFF, names) == names


def test_with_121_candidates_one_is_left_out_and_the_matching_name_is_kept():
    names = _names(121)
    selected = select_prompt_candidates(DIFF, names)
    assert len(selected) == 120
    assert selected[:60] == names[:60]
    assert selected[60] == "tests/test_x.py::test_new_target"
    assert names[119] not in selected


@pytest.mark.parametrize(("count", "has_source"), [(15, True), (16, False)])
def test_test_source_is_attached_up_to_15_candidates(tmp_path: Path, count: int, has_source: bool):
    names = [f"tests/test_x.py::test_{i}" for i in range(count)]
    (tmp_path / "tests").mkdir()
    body = "".join(f"def test_{i}():\n    assert {i} >= 0\n\n" for i in range(count))
    (tmp_path / "tests" / "test_x.py").write_text(body, encoding="utf-8")
    prompt, _ = build_prompt(DIFF, names, {}, repo_path=tmp_path)
    assert ("assert 3 >= 0" in prompt) is has_source


def test_test_source_and_diff_are_cut_only_when_longer_than_the_limit(tmp_path: Path):
    source = "def test_1():\n    assert 1 + 1 == 2"
    (tmp_path / "test_x.py").write_text(source + "\n", encoding="utf-8")
    diff_len = len(DIFF.raw_diff.strip())

    def prompt(**limits) -> str:
        return build_prompt(DIFF, ["test_x.py::test_1"], {}, repo_path=tmp_path, config=LLMConfig(**limits))[0]

    exact = prompt(max_test_snippet_chars=len(source), max_diff_chars=diff_len)
    assert f"{source}\n```" in exact
    assert "[diff truncated]" not in exact
    assert f"{source[:-1]}\n..." in prompt(max_test_snippet_chars=len(source) - 1)
    assert "[diff truncated]" in prompt(max_diff_chars=diff_len - 1)


def test_long_names_are_shortened_only_beyond_85_characters():
    fits = "tests/" + "a" * 79
    assert len(fits) == 85
    assert _shorten_nodeid_for_display(fits) == fits
    shortened = _shorten_nodeid_for_display(fits + "b")
    assert len(shortened) == 85
    assert shortened.endswith("...")


def test_words_need_three_letters_to_count_as_keywords():
    changed = _extract_diff_keywords("+ab_xyz = 1\n")
    assert "xyz" in changed
    assert "ab" not in changed
    header = _extract_diff_keywords("diff --git a/pq_rst.py b/pq_rst.py\n")
    assert "rst" in header
    assert "pq" not in header


def _parse(ids: list[int], reasons: str = "{}") -> tuple[list[str], dict[str, str]]:
    names = ["t1", "t2", "t3"]
    return validate_and_parse_response(f'{{"ordered_ids": {ids}, "reasons": {reasons}}}', names, names, names)


def test_first_and_last_id_are_accepted_with_their_reasons():
    order, reasons = _parse([3, 1], '{"3": "last", "1": "first", "0": "too low", "4": "too high"}')
    assert order == ["t3", "t1", "t2"]
    assert reasons == {"t3": "last", "t1": "first"}


@pytest.mark.parametrize("bad_id", [0, 4])
def test_ids_just_outside_the_list_are_rejected(bad_id: int):
    with pytest.raises(ValueError, match="unknown_test_id"):
        _parse([bad_id])


def test_mutant_can_change_the_last_line_but_not_the_one_after():
    source = "x = 1\ny = 2"
    assert apply_mutant(source, Mutant("m.py", 2, 4, 5, "CONST_INT", "2", "3")) == "x = 1\ny = 3"
    for line in (0, 3):
        with pytest.raises(ValueError, match="out of range"):
            apply_mutant(source, Mutant("m.py", line, 4, 5, "CONST_INT", "2", "3"))


def test_apfd_at_the_best_and_worst_possible_position():
    assert compute_apfd([1], 10) == 0.95
    assert compute_apfd([10], 10) == 0.05
    assert compute_apfd([1], 1) == 0.5


def test_a_run_without_any_failure_has_no_rank_and_no_apfd():
    passed = ExecutionResult(records=[TestRecord(1, "t1", "passed", 0.1), TestRecord(2, "t2", "passed", 0.2)])
    metrics = compute_metrics(passed, ["t1"])
    assert (metrics.first_fail_rank, metrics.time_to_first_failure_sec, metrics.apfd) == (None, None, None)
    assert (metrics.top5_fault_ratio, metrics.missed_failures_in_candidates) == (0.0, 0)
