"""Per-test coverage mapper using coverage.py with exact pytest nodeid contexts."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import subprocess
import tempfile
import time

from coverage import CoverageData

from .pytest_runner import PytestError, pytest_problem, run_pytest


_PLUGIN_CODE = '''
"""Temporary pytest plugin that switches coverage.py context per test nodeid."""
import json
import os
import coverage
import pytest

_cov = None
_started = []

def pytest_sessionstart(session):
    global _cov
    data_file = os.environ["RTP_COV_DATA_FILE"]
    source_dirs = [s for s in os.environ.get("RTP_COV_SOURCES", "").split(os.pathsep) if s]
    kwargs = {"data_file": data_file, "branch": False}
    if source_dirs:
        kwargs["source"] = source_dirs
    _cov = coverage.Coverage(**kwargs)
    _cov.start()

@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    # Start before the fixtures run, so code they execute is credited to the test that needs them.
    if _cov is not None:
        _started.append(item.nodeid)
        _cov.switch_context(item.nodeid)

def pytest_runtest_teardown(item, nextitem):
    if _cov is not None:
        _cov.switch_context("")

def pytest_sessionfinish(session, exitstatus):
    if _cov is not None:
        _cov.stop()
        _cov.save()
    with open(os.environ["RTP_COV_TESTS_FILE"], "w", encoding="utf-8") as f:
        json.dump(_started, f)
'''


@dataclass
class CoverageMap:
    """Mapping from pytest nodeid -> {relative_posix_file: [executed_line_numbers]}."""

    test_to_lines: dict[str, dict[str, list[int]]] = field(default_factory=dict)
    build_time_sec: float = 0.0
    total_tests: int = 0
    mapped_tests: int = 0
    source_dir: str = ""
    base_commit: str = ""

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "build_time_sec": self.build_time_sec,
            "total_tests": self.total_tests,
            "mapped_tests": self.mapped_tests,
            "source_dir": self.source_dir,
            "base_commit": self.base_commit,
            "test_to_lines": self.test_to_lines,
        }
        path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> CoverageMap:
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            test_to_lines=data.get("test_to_lines", {}),
            build_time_sec=float(data.get("build_time_sec", 0.0)),
            total_tests=int(data.get("total_tests", 0)),
            mapped_tests=int(data.get("mapped_tests", 0)),
            source_dir=str(data.get("source_dir", "")),
            base_commit=str(data.get("base_commit", "")),
        )


def current_commit(repo_path: Path, ref: str = "HEAD") -> str:
    """Commit id of ``ref``, or an empty string outside a git repo."""
    proc = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
        cwd=str(repo_path), capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _normalize_rel_path(measured_file: str, repo_root: Path) -> str | None:
    try:
        # With "relative_files" in the target's coverage settings the path is relative to the repo.
        rel = (repo_root / measured_file).resolve().relative_to(repo_root.resolve())
    except ValueError:
        return None
    return rel.as_posix()


def build_coverage_map(
    repo_path: Path,
    output_path: Path | None = None,
    source_dir: str | None = None,
    pytest_args: list[str] | None = None,
    timeout_sec: int = 300,
) -> CoverageMap:
    """Execute pytest once under coverage.py and collect per-test executed lines.

    Raises ``PytestError`` when the suite cannot be collected or when no test
    executed any measured line, because an empty map would silently turn every
    later run into the original order.
    """
    repo_path = repo_path.resolve()

    with tempfile.TemporaryDirectory(prefix="rtp_cov_") as tmpdir:
        data_file = Path(tmpdir) / ".coverage"
        tests_file = Path(tmpdir) / "tests.json"
        t0 = time.perf_counter()
        proc = run_pytest(
            repo_path,
            _PLUGIN_CODE,
            {
                "RTP_COV_DATA_FILE": str(data_file),
                "RTP_COV_TESTS_FILE": str(tests_file),
                "RTP_COV_SOURCES": str((repo_path / source_dir).resolve()) if source_dir else "",
                # The default core on Python 3.14 records each line only for the first test that runs it.
                "COVERAGE_CORE": "ctrace",
            },
            ["-q", *(pytest_args or [])],
            timeout_sec,
        )
        elapsed = time.perf_counter() - t0

        if proc.returncode not in (0, 1) or not data_file.exists():  # 1 means "some tests failed"
            raise pytest_problem(proc, "run the suite under coverage")

        cov_data = CoverageData(basename=str(data_file))
        cov_data.read()

        test_to_lines_sets: dict[str, dict[str, set[int]]] = {}
        for measured_file in cov_data.measured_files():
            rel_path = _normalize_rel_path(measured_file, repo_path)
            if rel_path is None:
                continue
            for lineno, ctx_list in cov_data.contexts_by_lineno(measured_file).items():
                for ctx in ctx_list:
                    if ctx:
                        test_to_lines_sets.setdefault(ctx, {}).setdefault(rel_path, set()).add(lineno)

        if not test_to_lines_sets:
            raise PytestError(
                f"no test executed any measured line below {source_dir or repo_path}; check --source-dir and --pytest-args"
            )

        cov_map = CoverageMap(
            test_to_lines={
                nodeid: {fp: sorted(lines) for fp, lines in sorted(files.items())}
                for nodeid, files in sorted(test_to_lines_sets.items())
            },
            build_time_sec=round(elapsed, 4),
            total_tests=len(json.loads(tests_file.read_text(encoding="utf-8"))),
            mapped_tests=len(test_to_lines_sets),
            source_dir=source_dir or "",
            base_commit=current_commit(repo_path),
        )

    if output_path is not None:
        cov_map.save(output_path)

    return cov_map
