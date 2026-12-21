"""Changes on lines that no test executes: the tests of the enclosing function become the candidates."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

from rtp_tool.cli import main
from rtp_tool.coverage_mapper import CoverageMap, build_coverage_map
from rtp_tool.diff_parser import DiffResult
from rtp_tool.function_fallback import widen_to_functions
from rtp_tool.rule_prioritizer import prioritize_by_rule

SOURCE = """import os

LIMIT = 3


@staticmethod
def outer(a, b=1):
    # comment

    def inner(x):
        return x

    return inner(a) + b


def other():
    return 0
"""
COVERAGE = CoverageMap(test_to_lines={"t::outer": {"m.py": [13]}, "t::inner": {"m.py": [11, 13]}, "t::other": {"m.py": [17]}})


def _widen(*lines: int) -> DiffResult:
    diff = DiffResult(changed_code_lines={"m.py": set(lines)}, diff_category="code_change")
    return widen_to_functions(diff, COVERAGE, {"m.py": SOURCE}.get)


def _candidates(*lines: int) -> list[str]:
    return prioritize_by_rule(_widen(*lines), COVERAGE, ["t::other", "t::outer", "t::inner"]).candidates


def test_ep_signature_decorator_comment_and_blank_line_use_the_enclosing_function():
    for line in (6, 7, 8, 9):
        assert _candidates(line) == ["t::inner", "t::outer"], line
    # The def line of the nested function belongs to the nested function only.
    assert _widen(10).changed_code_lines == {"m.py": {10, 11}}
    assert _candidates(10) == ["t::inner"]


def test_bva_first_and_last_line_of_a_function_and_the_lines_next_to_it():
    assert _widen(6).widened_to_functions is True
    assert _widen(5).widened_to_functions is False
    assert _widen(16).changed_code_lines == {"m.py": {16, 17}}
    assert _widen(15).widened_to_functions is False


def test_ep_covered_lines_and_module_level_lines_stay_as_they_are():
    assert _widen(13).changed_code_lines == {"m.py": {13}}
    assert _widen(8, 13).changed_code_lines == {"m.py": {8, 13}}
    assert _widen(3).changed_code_lines == {"m.py": {3}}


def test_fault_missing_or_broken_base_file_changes_nothing():
    diff = DiffResult(changed_code_lines={"m.py": {8}}, diff_category="code_change")
    for source in (None, "def broken(:\n"):
        assert widen_to_functions(diff, COVERAGE, lambda _path, text=source: text) is diff
    for lines in ({}, {"m.py": {8}}):
        renamed = DiffResult(changed_code_lines=lines, renamed_code_files={"m.py"}, diff_category="code_change")
        assert widen_to_functions(renamed, COVERAGE, {"m.py": SOURCE}.get) is renamed


def test_reason_says_whether_the_changed_line_or_its_function_was_covered():
    names = ["t::other", "t::outer", "t::inner"]
    assert prioritize_by_rule(_widen(13), COVERAGE, names).reasons["t::outer"] == "covers 1 changed line(s)"
    assert prioritize_by_rule(_widen(8), COVERAGE, names).reasons["t::inner"] == "covers 2 line(s) of the changed function"


def test_cli_finds_tests_for_a_changed_default_argument(tmp_path: Path, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "m.py").write_text("def f(x, step=1):\n    return x + step\n\n\ndef g():\n    return 0\n", encoding="utf-8")
    (repo / "test_m.py").write_text(
        "from m import f, g\n\ndef test_g():\n    assert g() == 0\n\ndef test_f():\n    assert f(1) == 2\n", encoding="utf-8"
    )
    for args in (["init"], ["config", "user.email", "t@example.com"], ["config", "user.name", "T"], ["add", "."], ["commit", "-m", "i"]):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    build_coverage_map(repo, output_path=tmp_path / "cov.json")
    (repo / "m.py").write_text("def f(x, step=2):\n    return x + step\n\n\ndef g():\n    return 0\n", encoding="utf-8")
    assert main(["run", "--repo", str(repo), "--coverage-map", str(tmp_path / "cov.json")]) == 1
    result = json.loads(capsys.readouterr().out)
    assert (result["fallback_used"], result["candidate_count"], result["metrics"]["first_fail_rank"]) == (False, 1, 1)
