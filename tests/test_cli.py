"""CLI smoke and subcommand tests for rtp_tool.cli."""

import json
from pathlib import Path
import subprocess

from rtp_tool.cli import main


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
    assert rc == 0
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
