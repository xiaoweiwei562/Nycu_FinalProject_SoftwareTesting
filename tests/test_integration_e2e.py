"""End-to-end integration test on a temporary git repository."""

import json
from pathlib import Path
import subprocess

from rtp_tool.coverage_mapper import build_coverage_map
from rtp_tool.diff_parser import get_git_diff, parse_unified_diff
from rtp_tool.llm_prioritizer import LLMConfig, prioritize_by_llm
from rtp_tool.metrics import compute_metrics
from rtp_tool.pytest_runner import collect_tests, run_ordered_tests
from rtp_tool.rule_prioritizer import prioritize_by_rule


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)


def test_end_to_end_pipeline_on_temp_repo(tmp_path: Path):
    repo = tmp_path / "sample_repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)

    (repo / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "pkg" / "math_ops.py").write_text(
        "def add(a, b):\n"
        "    return a + b\n\n"
        "def sub(a, b):\n"
        "    return a - b\n\n"
        "def mul(a, b):\n"
        "    return a * b\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_ops.py").write_text(
        "from pkg.math_ops import add, sub, mul\n\n"
        "def test_01_add():\n"
        "    assert add(2, 3) == 5\n\n"
        "def test_02_sub():\n"
        "    assert sub(5, 2) == 3\n\n"
        "def test_03_mul():\n"
        "    assert mul(3, 4) == 12\n",
        encoding="utf-8",
    )

    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "baseline")

    # 1. Build per-test coverage map on clean baseline.
    cov_path = tmp_path / "cov.json"
    cov_map = build_coverage_map(repo, output_path=cov_path, source_dir="pkg")
    assert cov_map.mapped_tests == 3
    assert cov_path.is_file()

    # 2. Inject a regression into mul() (tested by test_03_mul, last in original order).
    (repo / "pkg" / "math_ops.py").write_text(
        "def add(a, b):\n"
        "    return a + b\n\n"
        "def sub(a, b):\n"
        "    return a - b\n\n"
        "def mul(a, b):\n"
        "    return a + b\n",  # bug!
        encoding="utf-8",
    )

    raw_diff = get_git_diff(repo)
    diff = parse_unified_diff(raw_diff)
    assert diff.diff_category == "code_change"

    all_tests = collect_tests(repo)
    assert all_tests == [
        "tests/test_ops.py::test_01_add",
        "tests/test_ops.py::test_02_sub",
        "tests/test_ops.py::test_03_mul",
    ]

    # Original order finds failure at rank 3.
    orig_exec = run_ordered_tests(repo, all_tests)
    orig_metrics = compute_metrics(orig_exec, candidates=[])
    assert orig_metrics.first_fail_rank == 3

    # Rule order promotes test_03_mul to rank 1.
    rule_res = prioritize_by_rule(diff, cov_map, all_tests)
    assert rule_res.candidates == ["tests/test_ops.py::test_03_mul"]
    rule_exec = run_ordered_tests(repo, rule_res.ordered_tests, extra_overhead_sec=rule_res.latency_sec)
    rule_metrics = compute_metrics(rule_exec, rule_res.candidates)
    assert rule_metrics.first_fail_rank == 1
    assert rule_metrics.missed_failures_in_candidates == 0
    assert rule_metrics.apfd > orig_metrics.apfd

    # LLM (mock) keeps test_03_mul at rank 1 with reason.
    llm_res = prioritize_by_llm(
        diff,
        rule_res,
        all_tests,
        config=LLMConfig(provider="mock"),
        repo_path=repo,
        mock_fn=lambda _: json.dumps(
            {
                "ordered_tests": ["tests/test_ops.py::test_03_mul"],
                "reasons": {"tests/test_ops.py::test_03_mul": "directly calls mul()"},
            }
        ),
    )
    assert llm_res.fallback_used is False
    llm_exec = run_ordered_tests(repo, llm_res.ordered_tests)
    llm_metrics = compute_metrics(llm_exec, llm_res.candidates)
    assert llm_metrics.first_fail_rank == 1
