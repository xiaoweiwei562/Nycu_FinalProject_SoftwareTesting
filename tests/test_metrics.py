"""Unit tests for rtp_tool.metrics."""

import pytest

from rtp_tool.metrics import aggregate_runs, compute_apfd, compute_metrics
from rtp_tool.pytest_runner import ExecutionResult, TestRecord


def test_compute_apfd_exact_formula():
    # n=10 tests, failures at ranks 1 and 3:
    # 1 - (1+3)/(10*2) + 1/(2*10) = 1 - 0.2 + 0.05 = 0.85
    assert compute_apfd([1, 3], 10) == pytest.approx(0.85)
    assert compute_apfd([], 10) is None
    assert compute_apfd([1], 0) is None


def test_compute_metrics_and_missed_failures():
    exec_res = ExecutionResult(
        records=[
            TestRecord(rank=1, nodeid="t1", outcome="passed", elapsed_sec=0.1),
            TestRecord(rank=2, nodeid="t2", outcome="failed", elapsed_sec=0.25),
            TestRecord(rank=3, nodeid="t3", outcome="passed", elapsed_sec=0.3),
            TestRecord(rank=4, nodeid="t4", outcome="passed", elapsed_sec=0.4),
            TestRecord(rank=5, nodeid="t5", outcome="passed", elapsed_sec=0.5),
            TestRecord(rank=6, nodeid="t6", outcome="failed", elapsed_sec=0.6),
        ],
        total_wall_sec=0.6,
        extra_overhead_sec=0.2,
    )
    m = compute_metrics(exec_res, candidates=["t1", "t2", "t3"])
    assert m.total_tests == 6
    assert m.total_failures == 2
    assert m.first_fail_rank == 2
    assert m.time_to_first_failure_sec == pytest.approx(0.45)
    assert m.top5_fault_ratio == pytest.approx(0.5)
    assert m.missed_failures_in_candidates == 1
    assert m.apfd == pytest.approx(1 - (2 + 6) / 12 + 1 / 12)


def test_aggregate_runs_median_and_range():
    def _m(rank, ttff):
        exec_res = ExecutionResult(
            records=[
                TestRecord(rank=i, nodeid=f"t{i}", outcome="failed" if i == rank else "passed", elapsed_sec=ttff)
                for i in range(1, 6)
            ],
            total_wall_sec=1.0,
            extra_overhead_sec=0.0,
        )
        return compute_metrics(exec_res, candidates=["t1", "t2"])

    agg = aggregate_runs([_m(3, 0.3), _m(1, 0.1), _m(5, 0.5)])
    assert agg.num_runs == 3
    assert agg.first_fail_rank.median == 3.0
    assert agg.first_fail_rank.min == 1.0
    assert agg.first_fail_rank.max == 5.0
    assert agg.time_to_first_failure_sec.median == 0.3
