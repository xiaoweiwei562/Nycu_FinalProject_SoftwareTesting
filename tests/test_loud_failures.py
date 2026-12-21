"""The tool must never answer "nothing failed" when it could not look, or drop a failure it saw.

Every test here reproduces a silent wrong answer found in the final audit and failed before the fix.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest
import requests

from rtp_tool.cli import main
from rtp_tool.coverage_mapper import build_coverage_map
from rtp_tool.diff_parser import DiffResult, get_git_diff, parse_unified_diff
from rtp_tool.llm_prioritizer import LLMConfig, prioritize_by_llm
from rtp_tool.metrics import compute_metrics
from rtp_tool.pytest_runner import PytestError, collect_tests, run_ordered_tests
from rtp_tool.rule_prioritizer import PrioritizationResult, prioritize_by_rule


def _write(folder: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return folder


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)


def _commit_all(repo: Path) -> None:
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")


# ---- the change is so broken that the tests cannot even be imported ----

def test_import_error_is_reported_and_not_shown_as_zero_failures(tmp_path: Path, capsys):
    repo = _write(tmp_path / "repo", {"m.py": "def f():\n    return 1\n", "test_m.py": "from m import f\n\ndef test_f():\n    assert f()\n"})
    _commit_all(repo)
    (repo / "m.py").write_text("def renamed():\n    return 1\n", encoding="utf-8")
    with pytest.raises(PytestError, match="could not collect"):
        collect_tests(repo)
    assert main(["run", "--repo", str(repo), "--strategy", "original"]) == 2
    assert "cannot import name 'f'" in capsys.readouterr().err


def test_wrong_pytest_argument_is_reported(tmp_path: Path):
    repo = _write(tmp_path, {"test_a.py": "def test_a():\n    pass\n"})
    with pytest.raises(PytestError, match="no-such-option"):
        collect_tests(repo, pytest_args=["--no-such-option"])


# ---- collection does not depend on how the target project configures pytest ----

@pytest.mark.parametrize("addopts", ["-v", "-q", "-qq"])
def test_collection_works_with_verbosity_options_of_the_target(tmp_path: Path, addopts: str):
    repo = _write(tmp_path, {"pytest.ini": f"[pytest]\naddopts = {addopts}\n", "test_a.py": "def test_a():\n    pass\n"})
    assert collect_tests(repo) == ["test_a.py::test_a"]


def test_non_ascii_test_names_survive_collection_and_ordering(tmp_path: Path):
    repo = _write(tmp_path, {"test_甲.py": "def test_一():\n    pass\n\ndef test_二():\n    assert False\n"})
    names = collect_tests(repo)
    assert names == ["test_甲.py::test_一", "test_甲.py::test_二"]
    result = run_ordered_tests(repo, names[::-1])
    assert [r.nodeid for r in result.records] == names[::-1]
    assert result.first_fail_record.rank == 1


# ---- a failure outside the test body is still a failure ----

def test_failures_in_teardown_and_in_later_subtests_are_counted(tmp_path: Path):
    repo = _write(tmp_path, {"test_a.py": (
        "import unittest\nimport pytest\n\n@pytest.fixture\ndef broken():\n    yield\n    raise RuntimeError('teardown')\n\n"
        "def test_ok():\n    pass\n\ndef test_teardown(broken):\n    pass\n\n"
        "class TestSub(unittest.TestCase):\n    def test_sub(self):\n        for value in (1, 2):\n"
        "            with self.subTest(value=value):\n                self.assertEqual(value, 1)\n"
    )})
    result = run_ordered_tests(repo, collect_tests(repo))
    assert [r.nodeid.split("::")[-1] for r in result.failed_records] == ["test_teardown", "test_sub"]
    assert [r.rank for r in result.records] == [1, 2, 3]


def test_stop_on_first_fail_runs_nothing_after_it_and_leaves_unknown_metrics_empty(tmp_path: Path):
    repo = _write(tmp_path, {"test_a.py": (
        "from pathlib import Path\n\ndef test_1():\n    pass\n\ndef test_2():\n    assert False\n\n"
        "def test_3():\n    Path('ran_3').touch()\n\ndef test_4():\n    assert False\n"
    )})
    result = run_ordered_tests(repo, collect_tests(repo), stop_on_first_fail=True)
    assert [r.outcome for r in result.records] == ["passed", "failed"]
    assert not (repo / "ran_3").exists()
    assert result.exit_code == 1
    metrics = compute_metrics(result, [])
    assert (metrics.total_tests, metrics.first_fail_rank) == (4, 2)
    assert (metrics.apfd, metrics.top5_fault_ratio) == (None, None)
    # The failure is the last test: nothing was skipped, so every metric is known.
    complete = compute_metrics(run_ordered_tests(repo, collect_tests(repo)[:2], stop_on_first_fail=True, pytest_args=["-k", "test_1 or test_2"]), [])
    assert (complete.first_fail_rank, complete.apfd) == (2, 0.25)


# ---- coverage map ----

SHARED = {"pkg/__init__.py": "", "pkg/m.py": "def f():\n    return 1\n",
          "test_a.py": "from pkg.m import f\n\ndef test_1():\n    assert f()\n\ndef test_2():\n    assert f()\n"}


def test_every_test_is_mapped_whatever_coverage_core_is_the_default(tmp_path: Path, monkeypatch):
    # Python 3.14 uses "sysmon" by default, which credits a line only to the first test that runs it.
    monkeypatch.setenv("COVERAGE_CORE", "sysmon")
    cov = build_coverage_map(_write(tmp_path, SHARED), source_dir="pkg")
    assert (cov.mapped_tests, cov.total_tests) == (2, 2)
    assert cov.test_to_lines["test_a.py::test_2"] == {"pkg/m.py": [2]}


def test_empty_or_broken_coverage_build_is_an_error(tmp_path: Path):
    repo = _write(tmp_path, SHARED)
    with pytest.raises(PytestError, match="--source-dir"):
        build_coverage_map(repo, source_dir="typo")
    (repo / "test_b.py").write_text("import no_such_module\n", encoding="utf-8")
    with pytest.raises(PytestError, match="no_such_module"):
        build_coverage_map(repo, source_dir="pkg")


def test_relative_files_setting_of_the_target_is_understood(tmp_path: Path):
    repo = _write(tmp_path, {**SHARED, ".coveragerc": "[run]\nrelative_files = True\n"})
    cov = build_coverage_map(repo, source_dir="pkg")
    assert cov.test_to_lines["test_a.py::test_1"] == {"pkg/m.py": [2]}


def test_outdated_coverage_map_gives_a_warning(tmp_path: Path, capsys):
    repo = _write(tmp_path / "repo", SHARED)
    _commit_all(repo)
    cov_file = tmp_path / "cov.json"
    build_coverage_map(repo, output_path=cov_file, source_dir="pkg")
    command = ["prioritize", "--repo", str(repo), "--coverage-map", str(cov_file), "--pytest-args", "--ignore=none"]
    assert main(command) == 0
    assert "WARNING" not in capsys.readouterr().err
    _git(repo, "commit", "--allow-empty", "-m", "later")
    assert main(command) == 0
    assert "WARNING: the coverage map was built at" in capsys.readouterr().err


# ---- renamed module, provider error text, console encoding ----

def test_module_renamed_without_edits_selects_the_tests_that_ran_it(tmp_path: Path):
    repo = _write(tmp_path, {"pkg/m.py": "def f():\n    return 1\n", "a.py": "x = 1\n"})
    _commit_all(repo)
    _git(repo, "mv", "pkg/m.py", "pkg/n.py")
    diff = parse_unified_diff(get_git_diff(repo, base_ref="HEAD"))
    assert (diff.diff_category, diff.changed_code_files) == ("code_change", ["pkg/m.py"])
    from rtp_tool.coverage_mapper import CoverageMap
    cov = CoverageMap(test_to_lines={"t::a": {"a.py": [1]}, "t::f": {"pkg/m.py": [1, 2]}})
    assert prioritize_by_rule(diff, cov, ["t::a", "t::f"]).candidates == ["t::f"]


def test_server_explanation_is_kept_without_the_key(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "SECRET-KEY-123")

    def fake_post(url, **kwargs):
        resp = requests.Response()
        resp.status_code, resp.reason, resp.url = 400, "Bad Request", url
        resp._content = b'{"error": {"message": "context too long\\nfor SECRET-KEY-123"}}'
        return resp

    diff = DiffResult(changed_code_lines={"m.py": {1}}, diff_category="code_change", raw_diff="-a\n+b\n")
    rule = PrioritizationResult(strategy="rule", ordered_tests=["t::a"], candidates=["t::a"])
    with patch("rtp_tool.llm_prioritizer.requests.post", side_effect=fake_post):
        res = prioritize_by_llm(diff, rule, ["t::a"], config=LLMConfig(provider="groq"))
    assert "context too long" in res.fallback_reason
    assert "SECRET-KEY-123" not in res.fallback_reason


def test_result_is_printed_even_if_the_console_lacks_a_character(tmp_path: Path, monkeypatch):
    repo = _write(tmp_path, {"test_a.py": "import pytest\n\n@pytest.mark.parametrize('x', [1], ids=['a'])\ndef test_é(x):\n    pass\n"})
    _commit_all(repo)
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="ascii"))
    assert main(["prioritize", "--repo", str(repo), "--strategy", "original"]) == 0
    sys.stdout.flush()
    assert json.loads(raw.getvalue())["ordered_tests"] == ["test_a.py::test_é[a]"]
