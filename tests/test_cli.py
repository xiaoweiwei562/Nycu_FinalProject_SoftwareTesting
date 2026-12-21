"""CLI smoke and subcommand tests for rtp_tool.cli."""

import json
from pathlib import Path
import subprocess

import pytest

from rtp_tool.cli import main
from rtp_tool.rule_prioritizer import PrioritizationResult


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)


def test_cli_full_workflow(tmp_path: Path, capsys):
    repo = tmp_path / "cli_repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "pkg" / "logic.py").write_text(
        "def inc(x):\n    return x + 1\n\n"
        "def dec(x):\n    return x - 1\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_logic.py").write_text(
        "from pkg.logic import inc, dec\n\n"
        "def test_inc():\n    assert inc(1) == 2\n\n"
        "def test_dec():\n    assert dec(2) == 1\n",
        encoding="utf-8",
    )
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")

    cov_file = tmp_path / "cov.json"
    rc = main(["build-coverage", "--repo", str(repo), "--output", str(cov_file), "--source-dir", "pkg"])
    assert rc == 0
    assert cov_file.is_file()
    capsys.readouterr()

    # Introduce bug in dec()
    (repo / "pkg" / "logic.py").write_text(
        "def inc(x):\n    return x + 1\n\n"
        "def dec(x):\n    return x + 99\n",
        encoding="utf-8",
    )

    # prioritize subcommand (rule)
    pri_out = tmp_path / "pri.json"
    rc = main(
        [
            "prioritize",
            "--repo",
            str(repo),
            "--strategy",
            "rule",
            "--coverage-map",
            str(cov_file),
            "--output",
            str(pri_out),
        ]
    )
    assert rc == 0
    pri_data = json.loads(pri_out.read_text(encoding="utf-8"))
    assert pri_data["candidates"] == ["tests/test_logic.py::test_dec"]

    # prioritize subcommand (lexical baseline, no LLM call)
    lex_out = tmp_path / "lex.json"
    rc = main(
        [
            "prioritize",
            "--repo",
            str(repo),
            "--strategy",
            "lexical",
            "--coverage-map",
            str(cov_file),
            "--output",
            str(lex_out),
        ]
    )
    assert rc == 0
    lex_data = json.loads(lex_out.read_text(encoding="utf-8"))
    assert lex_data["strategy"] == "lexical"
    assert lex_data["candidates"] == ["tests/test_logic.py::test_dec"]

    # prioritize subcommand (additional-coverage baseline, no LLM call), printed instead of written
    capsys.readouterr()
    assert main(["prioritize", "--repo", str(repo), "--strategy", "additional", "--coverage-map", str(cov_file)]) == 0
    add_data = json.loads(capsys.readouterr().out)
    assert (add_data["strategy"], add_data["candidates"]) == ("additional", ["tests/test_logic.py::test_dec"])

    # prioritize subcommand (rrf) with the LLM call replaced by a stub, so CI needs no API key
    def _stub_llm(diff, rule_result, all_tests, config=None, repo_path=None):
        return PrioritizationResult(
            strategy="llm",
            ordered_tests=list(rule_result.ordered_tests),
            candidates=list(rule_result.candidates),
            latency_sec=0.01,
        )

    rrf_out = tmp_path / "rrf.json"
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("rtp_tool.cli.prioritize_by_llm", _stub_llm)
        rc = main(
            [
                "prioritize",
                "--repo",
                str(repo),
                "--strategy",
                "rrf",
                "--provider",
                "groq",
                "--coverage-map",
                str(cov_file),
                "--output",
                str(rrf_out),
            ]
        )
    assert rc == 0
    rrf_data = json.loads(rrf_out.read_text(encoding="utf-8"))
    assert rrf_data["strategy"] == "rrf"
    assert rrf_data["ordered_tests"][0] == "tests/test_logic.py::test_dec"

    # prioritize subcommand (llm) with the same stub: the CLI returns the LLM result as is
    llm_out = tmp_path / "llm.json"
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("rtp_tool.cli.prioritize_by_llm", _stub_llm)
        rc = main(
            ["prioritize", "--repo", str(repo), "--strategy", "llm", "--provider", "claude_cli",
             "--coverage-map", str(cov_file), "--output", str(llm_out)]
        )
    assert rc == 0
    llm_data = json.loads(llm_out.read_text(encoding="utf-8"))
    assert llm_data["strategy"] == "llm"
    assert llm_data["total_overhead_sec"] >= 0.01

    # run subcommand (original)
    run_out = tmp_path / "run.json"
    rc = main(
        [
            "run",
            "--repo",
            str(repo),
            "--strategy",
            "original",
            "--output",
            str(run_out),
        ]
    )
    assert rc == 1  # like pytest: a failing test makes the command fail
    run_data = json.loads(run_out.read_text(encoding="utf-8"))
    assert run_data["metrics"]["first_fail_rank"] == 2

    # benchmark subcommand (rule, 2 runs)
    bench_out = tmp_path / "bench.json"
    rc = main(
        [
            "benchmark",
            "--repo",
            str(repo),
            "--strategy",
            "rule",
            "--coverage-map",
            str(cov_file),
            "--runs",
            "2",
            "--output",
            str(bench_out),
        ]
    )
    assert rc == 0
    bench_data = json.loads(bench_out.read_text(encoding="utf-8"))
    assert bench_data["summary"]["num_runs"] == 2
    assert bench_data["summary"]["first_fail_rank"]["median"] == 1.0
    assert bench_data["fallback_used"] is False
    assert bench_data["fallback_runs"] == 0


def test_cli_prioritize_stdout_and_missing_coverage(tmp_path: Path, capsys):
    repo = tmp_path / "empty_repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_one.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")

    rc = main(["prioritize", "--repo", str(repo), "--strategy", "rule"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["fallback_used"] is True
    assert out["fallback_reason"] == "missing_coverage_map"
