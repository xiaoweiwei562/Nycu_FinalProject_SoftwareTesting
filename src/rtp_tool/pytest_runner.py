"""Collect pytest nodeids and run them in a specified deterministic order."""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


# Nodeids are written to a file: the printed list changes with -v / -q in the target's own
# configuration and with the console encoding.
_COLLECT_PLUGIN_CODE = '''
"""Temporary pytest plugin that writes the collected nodeids to a file."""
import json
import os

def pytest_collection_finish(session):
    with open(os.environ["RTP_COLLECT_FILE"], "w", encoding="utf-8") as f:
        json.dump([item.nodeid for item in session.items], f)
'''

_ORDER_PLUGIN_CODE = '''
"""Temporary pytest plugin that reorders tests and records per-test timing."""
import json
import os
import time
import pytest

_t0 = None
_results = []
_stop_on_fail = False
_session = None

@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(session, config, items):
    order_file = os.environ["RTP_ORDER_FILE"]
    with open(order_file, "r", encoding="utf-8") as f:
        desired = json.load(f)
    rank_map = {nodeid: idx for idx, nodeid in enumerate(desired)}
    fallback_start = len(desired)
    items.sort(key=lambda item: rank_map.get(item.nodeid, fallback_start))

def pytest_sessionstart(session):
    global _t0, _stop_on_fail, _session
    _session = session
    _t0 = time.perf_counter()
    _stop_on_fail = os.environ.get("RTP_STOP_ON_FAIL", "0") == "1"

def pytest_runtest_logreport(report):
    failed = report.outcome == "failed"
    if report.when == "call" or failed or (report.when == "setup" and report.outcome == "skipped"):
        elapsed = time.perf_counter() - _t0 if _t0 is not None else 0.0
        _results.append({
            "nodeid": report.nodeid,
            "outcome": report.outcome,
            "when": report.when,
            "elapsed_sec": round(elapsed, 6),
        })
        if failed and _stop_on_fail:
            _session.shouldfail = "stopped after the first failure"

def pytest_sessionfinish(session, exitstatus):
    out_file = os.environ["RTP_RESULTS_FILE"]
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(_results, f, indent=2)
'''


class PytestError(RuntimeError):
    """pytest could not collect or run the suite, so there is no result to rank."""


@dataclass
class TestRecord:
    """Single executed test record."""

    __test__ = False  # the name starts with "Test", but this is not a test class

    rank: int
    nodeid: str
    outcome: str
    elapsed_sec: float


@dataclass
class ExecutionResult:
    """Result of executing a pytest suite in a given order."""

    records: list[TestRecord] = field(default_factory=list)
    total_wall_sec: float = 0.0
    extra_overhead_sec: float = 0.0
    exit_code: int = 0
    planned_tests: int = 0
    stopped_early: bool = False

    @property
    def failed_records(self) -> list[TestRecord]:
        return [r for r in self.records if r.outcome == "failed"]

    @property
    def first_fail_record(self) -> TestRecord | None:
        fails = self.failed_records
        return fails[0] if fails else None

    @property
    def time_to_first_failure_sec(self) -> float | None:
        first = self.first_fail_record
        if first is None:
            return None
        return round(self.extra_overhead_sec + first.elapsed_sec, 6)


def neutral_pytest_args() -> list[str]:
    """Options that keep plugins installed next to the target from splitting the run or tracing it twice."""
    args = []
    if find_spec("xdist"):
        args.append("-n0")
    if find_spec("pytest_cov"):
        args.append("--no-cov")
    return args


def run_pytest(
    repo_path: Path,
    plugin_code: str,
    env_vars: dict[str, str],
    pytest_args: list[str],
    timeout_sec: int,
) -> subprocess.CompletedProcess:
    """Run pytest in ``repo_path`` with a temporary plugin; shared by collection, ordering and coverage."""
    with tempfile.TemporaryDirectory(prefix="rtp_plugin_") as tmpdir:
        (Path(tmpdir) / "rtp_temp_plugin.py").write_text(plugin_code, encoding="utf-8")
        env = os.environ.copy()
        env.update(env_vars)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        # Without this, the captured output uses the console code page and breaks on Chinese Windows.
        env["PYTHONIOENCODING"] = "utf-8"
        search_path = [tmpdir, str(repo_path), env.get("PYTHONPATH", "")]
        env["PYTHONPATH"] = os.pathsep.join(p for p in search_path if p)
        return subprocess.run(
            [sys.executable, "-m", "pytest", "-p", "rtp_temp_plugin", *neutral_pytest_args(), *pytest_args],
            cwd=str(repo_path),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
        )


def pytest_problem(proc: subprocess.CompletedProcess, action: str) -> PytestError:
    """Describe a failed pytest call with the last lines of its output."""
    tail = "\n".join((proc.stdout + "\n" + proc.stderr).strip().splitlines()[-12:])
    return PytestError(f"pytest could not {action} (exit code {proc.returncode}):\n{tail}")


def collect_tests(
    repo_path: Path,
    pytest_args: list[str] | None = None,
    timeout_sec: int = 120,
) -> list[str]:
    """Return exact pytest nodeids in default collection order.

    Raises ``PytestError`` when a test file cannot even be imported or the
    arguments are wrong: an empty list would look like "nothing failed".
    """
    repo_path = repo_path.resolve()
    with tempfile.TemporaryDirectory(prefix="rtp_collect_") as tmpdir:
        out_file = Path(tmpdir) / "nodeids.json"
        proc = run_pytest(
            repo_path,
            _COLLECT_PLUGIN_CODE,
            {"RTP_COLLECT_FILE": str(out_file)},
            ["--collect-only", "-q", *(pytest_args or [])],
            timeout_sec,
        )
        if proc.returncode not in (0, 5) or not out_file.is_file():  # 5 means "no tests found"
            raise pytest_problem(proc, "collect the tests")
        return json.loads(out_file.read_text(encoding="utf-8"))


def _merge_reports(raw_records: list[dict]) -> list[TestRecord]:
    """One record per test in execution order; a failed subtest or teardown makes the whole test failed."""
    records: dict[str, TestRecord] = {}
    for item in raw_records:
        known = records.get(item["nodeid"])
        if known is None:
            records[item["nodeid"]] = TestRecord(
                rank=len(records) + 1,
                nodeid=item["nodeid"],
                outcome=item["outcome"],
                elapsed_sec=float(item["elapsed_sec"]),
            )
        elif item["outcome"] == "failed" and known.outcome != "failed":
            known.outcome = "failed"
            known.elapsed_sec = float(item["elapsed_sec"])
    return list(records.values())


def run_ordered_tests(
    repo_path: Path,
    ordered_nodeids: list[str],
    extra_overhead_sec: float = 0.0,
    stop_on_first_fail: bool = False,
    pytest_args: list[str] | None = None,
    timeout_sec: int = 300,
) -> ExecutionResult:
    """Run pytest in ``ordered_nodeids`` order and record per-test timing and outcome."""
    with tempfile.TemporaryDirectory(prefix="rtp_run_") as tmpdir:
        order_file = Path(tmpdir) / "order.json"
        order_file.write_text(json.dumps(ordered_nodeids), encoding="utf-8")
        results_file = Path(tmpdir) / "results.json"
        t0 = time.perf_counter()
        proc = run_pytest(
            repo_path.resolve(),
            _ORDER_PLUGIN_CODE,
            {
                "RTP_ORDER_FILE": str(order_file),
                "RTP_RESULTS_FILE": str(results_file),
                "RTP_STOP_ON_FAIL": "1" if stop_on_first_fail else "0",
            },
            ["-q", "--no-header", *(pytest_args or [])],
            timeout_sec,
        )
        total_wall = time.perf_counter() - t0
        raw_records = json.loads(results_file.read_text(encoding="utf-8")) if results_file.exists() else []

    records = _merge_reports(raw_records)
    return ExecutionResult(
        records=records,
        total_wall_sec=round(total_wall, 6),
        extra_overhead_sec=round(extra_overhead_sec, 6),
        exit_code=proc.returncode,
        planned_tests=len(ordered_nodeids),
        stopped_early=stop_on_first_fail and len(records) < len(ordered_nodeids),
    )
