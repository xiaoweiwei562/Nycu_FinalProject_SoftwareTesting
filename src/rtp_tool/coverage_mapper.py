"""Per-test coverage mapper using coverage.py with exact pytest nodeid contexts."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from coverage import CoverageData


_PLUGIN_CODE = '''
"""Temporary pytest plugin that switches coverage.py context per test nodeid."""
import os
import coverage
import pytest

_cov = None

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
        _cov.switch_context(item.nodeid)

def pytest_runtest_teardown(item, nextitem):
    if _cov is not None:
        _cov.switch_context("")

def pytest_sessionfinish(session, exitstatus):
    if _cov is not None:
        _cov.stop()
        _cov.save()
'''


@dataclass
class CoverageMap:
    """Mapping from pytest nodeid -> {relative_posix_file: [executed_line_numbers]}."""

    test_to_lines: dict[str, dict[str, list[int]]] = field(default_factory=dict)
    build_time_sec: float = 0.0
    total_tests: int = 0
    mapped_tests: int = 0
    source_dir: str = ""

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "build_time_sec": self.build_time_sec,
            "total_tests": self.total_tests,
            "mapped_tests": self.mapped_tests,
            "source_dir": self.source_dir,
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
        )


def _normalize_rel_path(abs_file: str, repo_root: Path) -> str | None:
    try:
        rel = Path(abs_file).resolve().relative_to(repo_root.resolve())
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
    """Execute pytest once under coverage.py and collect per-test executed lines."""
    repo_path = repo_path.resolve()
    args = list(pytest_args) if pytest_args else []

    with tempfile.TemporaryDirectory(prefix="rtp_cov_") as tmpdir:
        tmp = Path(tmpdir)
        plugin_path = tmp / "rtp_cov_plugin.py"
        plugin_path.write_text(_PLUGIN_CODE, encoding="utf-8")
        data_file = tmp / ".coverage"

        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["RTP_COV_DATA_FILE"] = str(data_file)
        if source_dir:
            src_abs = str((repo_path / source_dir).resolve())
            env["RTP_COV_SOURCES"] = src_abs
        existing_py = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            f"{tmp}{os.pathsep}{repo_path}{os.pathsep}{existing_py}"
            if existing_py
            else f"{tmp}{os.pathsep}{repo_path}"
        )

        cmd = [sys.executable, "-m", "pytest", "-q", "-p", "rtp_cov_plugin", *args]
        t0 = time.perf_counter()
        proc = subprocess.run(
            cmd,
            cwd=str(repo_path),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
        )
        elapsed = time.perf_counter() - t0

        if not data_file.exists():
            raise RuntimeError(
                f"Coverage data file was not produced (pytest exit={proc.returncode}).\n"
                f"STDOUT:\n{proc.stdout[-1000:]}\nSTDERR:\n{proc.stderr[-1000:]}"
            )

        cov_data = CoverageData(basename=str(data_file))
        cov_data.read()

        test_to_lines_sets: dict[str, dict[str, set[int]]] = {}
        all_contexts: set[str] = set()
        for measured_file in cov_data.measured_files():
            rel_path = _normalize_rel_path(measured_file, repo_path)
            if rel_path is None:
                continue
            contexts_by_line = cov_data.contexts_by_lineno(measured_file)
            for lineno, ctx_list in contexts_by_line.items():
                for ctx in ctx_list:
                    if not ctx:
                        continue
                    all_contexts.add(ctx)
                    test_to_lines_sets.setdefault(ctx, {}).setdefault(rel_path, set()).add(lineno)

        test_to_lines: dict[str, dict[str, list[int]]] = {
            nodeid: {fp: sorted(lines) for fp, lines in sorted(files.items())}
            for nodeid, files in sorted(test_to_lines_sets.items())
        }

        cov_map = CoverageMap(
            test_to_lines=test_to_lines,
            build_time_sec=round(elapsed, 4),
            total_tests=len(all_contexts),
            mapped_tests=len(test_to_lines),
            source_dir=source_dir or "",
        )

    if output_path is not None:
        cov_map.save(output_path)

    return cov_map
