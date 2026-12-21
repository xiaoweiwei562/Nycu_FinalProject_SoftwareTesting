"""Evaluation metrics and aggregation helpers for regression test prioritization."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import statistics

from .pytest_runner import ExecutionResult


@dataclass
class RunMetrics:
    """Metrics computed for a single ordered test execution."""

    total_tests: int
    total_failures: int
    candidate_count: int
    first_fail_rank: int | None
    time_to_first_failure_sec: float | None
    top5_fault_ratio: float | None
    apfd: float | None
    missed_failures_in_candidates: int
    total_wall_sec: float
    extra_overhead_sec: float

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class MetricSummary:
    """Median and range (min, max) across repeated runs."""

    median: float | None
    min: float | None
    max: float | None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class AggregatedMetrics:
    """Aggregated summary statistics across multiple runs of one strategy on one case."""

    num_runs: int
    first_fail_rank: MetricSummary
    time_to_first_failure_sec: MetricSummary
    top5_fault_ratio: MetricSummary
    apfd: MetricSummary
    missed_failures_in_candidates: MetricSummary
    extra_overhead_sec: MetricSummary

    def to_dict(self) -> dict:
        return {
            "num_runs": self.num_runs,
            "first_fail_rank": self.first_fail_rank.to_dict(),
            "time_to_first_failure_sec": self.time_to_first_failure_sec.to_dict(),
            "top5_fault_ratio": self.top5_fault_ratio.to_dict(),
            "apfd": self.apfd.to_dict(),
            "missed_failures_in_candidates": self.missed_failures_in_candidates.to_dict(),
            "extra_overhead_sec": self.extra_overhead_sec.to_dict(),
        }


def compute_apfd(fail_ranks: list[int], total_tests: int) -> float | None:
    """Compute Average Percentage of Faults Detected (APFD).

    Formula: 1 - (sum(TF_i) / (n * m)) + 1 / (2 * n)
    where n = total_tests, m = len(fail_ranks), TF_i = 1-based rank of failing test i.

    Every failing test counts as one fault, because which failures share a cause
    is not known in general. When a change is known to hold a single fault, pass
    only the first rank to get the textbook value.
    """
    n = total_tests
    m = len(fail_ranks)
    if n <= 0 or m <= 0:
        return None
    value = 1.0 - (sum(fail_ranks) / (n * m)) + (1.0 / (2.0 * n))
    return round(value, 6)


def compute_metrics(execution: ExecutionResult, candidates: list[str]) -> RunMetrics:
    """Compute all evaluation metrics from an ExecutionResult."""
    total_tests = execution.planned_tests if execution.stopped_early else len(execution.records)
    failed = execution.failed_records
    total_failures = len(failed)
    fail_ranks = [r.rank for r in failed]

    first_fail_rank = fail_ranks[0] if fail_ranks else None
    ttff = execution.time_to_first_failure_sec
    top5_hits = sum(1 for r in fail_ranks if r <= 5)
    top5_ratio = round(top5_hits / total_failures, 6) if total_failures > 0 else 0.0
    apfd = compute_apfd(fail_ranks, total_tests)
    if execution.stopped_early:
        # The failures after the first one were never run, so these two are unknown.
        top5_ratio = apfd = None

    candidate_set = set(candidates)
    missed = sum(1 for r in failed if r.nodeid not in candidate_set) if candidates else total_failures

    return RunMetrics(
        total_tests=total_tests,
        total_failures=total_failures,
        candidate_count=len(candidates),
        first_fail_rank=first_fail_rank,
        time_to_first_failure_sec=ttff,
        top5_fault_ratio=top5_ratio,
        apfd=apfd,
        missed_failures_in_candidates=missed,
        total_wall_sec=execution.total_wall_sec,
        extra_overhead_sec=execution.extra_overhead_sec,
    )


def _summarize(values: list[float | int | None]) -> MetricSummary:
    clean = [float(v) for v in values if v is not None]
    if not clean:
        return MetricSummary(median=None, min=None, max=None)
    return MetricSummary(
        median=round(float(statistics.median(clean)), 6),
        min=round(min(clean), 6),
        max=round(max(clean), 6),
    )


def aggregate_runs(runs: list[RunMetrics]) -> AggregatedMetrics:
    """Aggregate repeated runs using median and range (min, max)."""
    return AggregatedMetrics(
        num_runs=len(runs),
        first_fail_rank=_summarize([r.first_fail_rank for r in runs]),
        time_to_first_failure_sec=_summarize([r.time_to_first_failure_sec for r in runs]),
        top5_fault_ratio=_summarize([r.top5_fault_ratio for r in runs]),
        apfd=_summarize([r.apfd for r in runs]),
        missed_failures_in_candidates=_summarize([r.missed_failures_in_candidates for r in runs]),
        extra_overhead_sec=_summarize([r.extra_overhead_sec for r in runs]),
    )
