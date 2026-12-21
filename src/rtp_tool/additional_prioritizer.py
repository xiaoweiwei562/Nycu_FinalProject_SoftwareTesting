"""Baseline without an LLM: rule order, with ties broken by greedy additional coverage."""

from __future__ import annotations

from itertools import groupby
import time

from .coverage_mapper import CoverageMap
from .rule_prioritizer import PrioritizationResult


def _coverage_bits(candidates: list[str], coverage_map: CoverageMap) -> dict[str, int]:
    """Covered lines of every candidate as one integer with a bit per (file, line)."""
    bit_of: dict[tuple[str, int], int] = {}
    bits = {}
    for nodeid in candidates:
        value = 0
        for rel_file, lines in coverage_map.test_to_lines.get(nodeid, {}).items():
            for line in lines:
                value |= 1 << bit_of.setdefault((rel_file, line), len(bit_of))
        bits[nodeid] = value
    return bits


def prioritize_by_additional(
    rule_result: PrioritizationResult,
    coverage_map: CoverageMap | None,
    all_tests: list[str],
) -> PrioritizationResult:
    """Keep the rule score first; among equal scores take the test that adds most lines not covered yet.

    This is the classic "additional statement coverage" order from the test
    prioritization literature, applied where the rule score cannot decide. Once
    the chosen tests cover everything the rest can reach, a new round starts.
    Remaining ties keep the rule order. Falls back to the rule order when there
    are no candidates.
    """
    t0 = time.perf_counter()
    candidates = list(rule_result.candidates)
    if not candidates or coverage_map is None:
        return PrioritizationResult(
            strategy="additional",
            ordered_tests=list(rule_result.ordered_tests),
            candidates=candidates,
            scores=dict(rule_result.scores),
            reasons=dict(rule_result.reasons),
            latency_sec=round(time.perf_counter() - t0, 6),
            fallback_used=True,
            fallback_reason=rule_result.fallback_reason or "no_candidates",
        )

    bits = _coverage_bits(candidates, coverage_map)
    ranked: list[str] = []
    reasons: dict[str, str] = {}
    covered = 0
    for score, group in groupby(candidates, key=lambda t: rule_result.scores[t]):
        left = list(group)
        while left:
            gains = [(bits[t] & ~covered).bit_count() for t in left]
            best = max(gains)
            if best == 0 and covered:
                covered = 0
                continue
            chosen = left.pop(gains.index(best))
            covered |= bits[chosen]
            ranked.append(chosen)
            reasons[chosen] = f"covers {score} changed line(s), adds {best} line(s) not covered yet"

    chosen_set = set(ranked)
    return PrioritizationResult(
        strategy="additional",
        ordered_tests=ranked + [t for t in all_tests if t not in chosen_set],
        candidates=ranked,
        scores=dict(rule_result.scores),
        reasons=reasons,
        latency_sec=round(time.perf_counter() - t0, 6),
        fallback_used=False,
    )
