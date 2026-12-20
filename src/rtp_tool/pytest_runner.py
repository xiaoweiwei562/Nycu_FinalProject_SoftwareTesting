"""Collect pytest nodeids and run them in a specified deterministic order."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


_ORDER_PLUGIN_CODE = '''
"""Temporary pytest plugin that reorders tests and records per-test timing."""
import json
import os
import time

_t0 = None
_results = []
_stop_on_fail = False
_seen_fail = False

def pytest_collection_modifyitems(session, config, items):
    order_file = os.environ["RTP_ORDER_FILE"]
    with open(order_file, "r", encoding="utf-8") as f:
        desired = json.load(f)
    rank_map = {nodeid: idx for idx, nodeid in enumerate(desired)}
    fallback_start = len(desired)
    items.sort(key=lambda item: rank_map.get(item.nodeid, fallback_start))

def pytest_sessionstart(session):
    global _t0, _stop_on_fail
    _t0 = time.perf_counter()
    _stop_on_fail = os.environ.get("RTP_STOP_ON_FAIL", "0") == "1"

def pytest_runtest_logreport(report):
    global _seen_fail
    if report.when == "call" or (report.when == "setup" and report.outcome in ("failed", "skipped")):
        elapsed = time.perf_counter() - _t0 if _t0 is not None else 0.0
        _results.append({
            "nodeid": report.nodeid,
            "outcome": report.outcome,
            "when": report.when,
            "elapsed_sec": round(elapsed, 6),
        })
        if report.outcome == "failed" and _stop_on_fail:
            _seen_fail = True
            report.session_should_stop = True

def pytest_runtest_protocol(item, nextitem):
    if _stop_on_fail and _seen_fail:
        item.session.shouldstop = "RTP stop on first failure"
    return None

def pytest_sessionfinish(session, exitstatus):
    out_file = os.environ["RTP_RESULTS_FILE"]
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(_results, f, indent=2)
'''


@dataclass
class TestRecord:
    """Single executed test record."""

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


def collect_tests(
    repo_path: Path,
    pytest_args: list[str] | None = None,
    timeout_sec: int = 120,
) -> list[str]:
    """Return exact pytest nodeids in default collection order."""
    repo_path = repo_path.resolve()
    args = list(pytest_args) if pytest_args else []
    env = os.environ.copy()
    existing_py = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{repo_path}{os.pathsep}{existing_py}" if existing_py else str(repo_path)

    cmd = [sys.executable, "-m", "pytest", "--collect-only", "-q", *args]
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
    nodeids: list[str] = []
    for line in proc.stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(("no tests collected", "==", "warnings summary")):
            break
        if "::" in stripped and not stripped.startswith(("ERROR", "WARN")):
            nodeids.append(stripped)
    return nodeids


def run_ordered_tests(
    repo_path: Path,
    ordered_nodeids: list[str],
    extra_overhead_sec: float = 0.0,
    stop_on_first_fail: bool = False,
    pytest_args: list[str] | None = None,
    timeout_sec: int = 300,
) -> ExecutionResult:
    """Run pytest in ``ordered_nodeids`` order and record per-test timing and outcome."""
    repo_path = repo_path.resolve()
    args = list(pytest_args) if pytest_args else []

    with tempfile.TemporaryDirectory(prefix="rtp_run_") as tmpdir:
        tmp = Path(tmpdir)
        plugin_path = tmp / "rtp_order_plugin.py"
        plugin_path.write_text(_ORDER_PLUGIN_CODE, encoding="utf-8")

        order_file = tmp / "order.json"
        order_file.write_text(json.dumps(ordered_nodeids), encoding="utf-8")
        results_file = tmp / "results.json"

        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["RTP_ORDER_FILE"] = str(order_file)
        env["RTP_RESULTS_FILE"] = str(results_file)
        env["RTP_STOP_ON_FAIL"] = "1" if stop_on_first_fail else "0"
        existing_py = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            f"{tmp}{os.pathsep}{repo_path}{os.pathsep}{existing_py}"
            if existing_py
            else f"{tmp}{os.pathsep}{repo_path}"
        )

        cmd = [sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "rtp_order_plugin", *args]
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
        total_wall = time.perf_counter() - t0

        raw_records = json.loads(results_file.read_text(encoding="utf-8")) if results_file.exists() else []
        # Deduplicate keeping first terminal outcome per nodeid in execution order.
        records: list[TestRecord] = []
        seen: set[str] = set()
        for item in raw_records:
            nodeid = item["nodeid"]
            if nodeid in seen:
                continue
            seen.add(nodeid)
            records.append(
                TestRecord(
                    rank=len(records) + 1,
                    nodeid=nodeid,
                    outcome=item["outcome"],
                    elapsed_sec=float(item["elapsed_sec"]),
                )
            )

    return ExecutionResult(
        records=records,
        total_wall_sec=round(total_wall, 6),
        extra_overhead_sec=round(extra_overhead_sec, 6),
        exit_code=proc.returncode,
    )
