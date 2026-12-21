"""Rule-based regression test prioritizer using coverage line overlap."""

from __future__ import annotations

from dataclasses import dataclass, field
import time

from .coverage_mapper import CoverageMap
from .diff_parser import DiffResult


@dataclass
class PrioritizationResult:
    """Output of any test prioritization strategy."""

    strategy: str
    ordered_tests: list[str]
    candidates: list[str] = field(default_factory=list)
    scores: dict[str, int] = field(default_factory=dict)
    reasons: dict[str, str] = field(default_factory=dict)
    latency_sec: float = 0.0
    fallback_used: bool = False
    fallback_reason: str = ""
    audit_log_path: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0


def prioritize_by_rule(
    diff: DiffResult,
    coverage_map: CoverageMap | None,
    all_tests: list[str],
) -> PrioritizationResult:
    """Rank tests covering more changed lines earlier, preserving original order on ties.

    Falls back to original test order if coverage is missing, there are no code
    changes, or no test covers any changed line.
    """
    t0 = time.perf_counter()

    if coverage_map is None:
        return PrioritizationResult(
            strategy="rule",
            ordered_tests=list(all_tests),
            latency_sec=round(time.perf_counter() - t0, 6),
            fallback_used=True,
            fallback_reason="missing_coverage_map",
        )

    if diff.diff_category != "code_change":
        return PrioritizationResult(
            strategy="rule",
            ordered_tests=list(all_tests),
            latency_sec=round(time.perf_counter() - t0, 6),
            fallback_used=True,
            fallback_reason=diff.diff_category,
        )

    original_index = {nodeid: idx for idx, nodeid in enumerate(all_tests)}
    scores: dict[str, int] = {}

    for nodeid in all_tests:
        cov_files = coverage_map.test_to_lines.get(nodeid)
        if not cov_files:
            continue
        overlap = 0
        for rel_file, changed_lines in diff.changed_code_lines.items():
            executed = cov_files.get(rel_file)
            if not executed:
                continue
            overlap += len(changed_lines.intersection(executed))
        overlap += sum(len(cov_files.get(rel_file, ())) for rel_file in diff.renamed_code_files)
        if overlap > 0:
            scores[nodeid] = overlap

    if not scores:
        return PrioritizationResult(
            strategy="rule",
            ordered_tests=list(all_tests),
            latency_sec=round(time.perf_counter() - t0, 6),
            fallback_used=True,
            fallback_reason="no_candidates",
        )

    candidates = sorted(scores.keys(), key=lambda t: (-scores[t], original_index[t]))
    candidate_set = set(candidates)
    remainder = [t for t in all_tests if t not in candidate_set]
    what = "line(s) of the changed function" if diff.widened_to_functions else "changed line(s)"
    reasons = {t: f"covers {scores[t]} {what}" for t in candidates}

    return PrioritizationResult(
        strategy="rule",
        ordered_tests=candidates + remainder,
        candidates=candidates,
        scores=scores,
        reasons=reasons,
        latency_sec=round(time.perf_counter() - t0, 6),
        fallback_used=False,
    )
