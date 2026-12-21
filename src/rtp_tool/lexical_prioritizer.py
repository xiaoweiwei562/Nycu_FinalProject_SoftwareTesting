"""Name-overlap baseline: reorder candidates by diff / test-name token overlap (no LLM)."""

from __future__ import annotations

import re
import time

from .diff_parser import DiffResult
from .llm_prioritizer import _extract_diff_keywords, _shorten_nodeid_for_display
from .rule_prioritizer import PrioritizationResult

_TOKEN_RE = re.compile(r"[a-z][a-z0-9]{2,}")


def name_overlap_score(nodeid: str, keywords: set[str]) -> int:
    """Count distinct diff identifiers that also appear in the test nodeid."""
    short = _shorten_nodeid_for_display(nodeid, max_len=300).lower()
    tokens = set(_TOKEN_RE.findall(short))
    return len(tokens.intersection(keywords))


def prioritize_by_lexical(
    diff: DiffResult,
    rule_result: PrioritizationResult,
    all_tests: list[str],
) -> PrioritizationResult:
    """Rank candidates by name overlap with the diff, keeping rule order on ties.

    This is the control group for the LLM strategy. It reads the changed lines
    of the git diff and the candidate test names and only does string matching,
    so a gain the LLM shows over it is not plain name matching. It ignores the
    function name in the ``@@`` hunk header, which the LLM prompt does show;
    benchmarks/analyze_validity.py reports a hunk-aware variant as a check.
    Falls back to the rule order when there are no candidates.
    """
    t0 = time.perf_counter()
    candidates = list(rule_result.candidates)

    if not candidates:
        return PrioritizationResult(
            strategy="lexical",
            ordered_tests=list(rule_result.ordered_tests),
            candidates=[],
            scores=dict(rule_result.scores),
            reasons=dict(rule_result.reasons),
            latency_sec=round(time.perf_counter() - t0, 6),
            fallback_used=True,
            fallback_reason=rule_result.fallback_reason or "no_candidates",
        )

    keywords = _extract_diff_keywords(diff.raw_diff)
    overlap = {t: name_overlap_score(t, keywords) for t in candidates}
    rule_pos = {t: idx for idx, t in enumerate(candidates)}
    ranked = sorted(candidates, key=lambda t: (-overlap[t], rule_pos[t]))

    cand_set = set(ranked)
    remainder = [t for t in all_tests if t not in cand_set]
    reasons = {t: f"name overlap {overlap[t]} token(s)" for t in ranked}

    return PrioritizationResult(
        strategy="lexical",
        ordered_tests=ranked + remainder,
        candidates=ranked,
        scores=overlap,
        reasons=reasons,
        latency_sec=round(time.perf_counter() - t0, 6),
        fallback_used=False,
    )
