"""Hybrid Reciprocal Rank Fusion (RRF) combining rule and LLM rankings."""

from __future__ import annotations

import time

from .rule_prioritizer import PrioritizationResult


def prioritize_by_rrf(
    rule_result: PrioritizationResult,
    llm_result: PrioritizationResult,
    all_tests: list[str],
    k: int = 60,
    w_rule: float = 1.0,
    w_llm: float = 1.0,
) -> PrioritizationResult:
    """Fuse candidate rankings from rule and LLM via Reciprocal Rank Fusion.

    For each candidate test ``t`` with 1-based ranks ``r_rule`` and ``r_llm``:
        ``score(t) = w_rule / (k + r_rule) + w_llm / (k + r_llm)``

    Falls back to ``rule_result`` when there are no candidates or when the LLM
    call itself fell back.
    """
    t0 = time.perf_counter()

    candidates = list(rule_result.candidates)
    if not candidates or llm_result.fallback_used:
        return PrioritizationResult(
            strategy="rrf",
            ordered_tests=list(rule_result.ordered_tests),
            candidates=candidates,
            scores=dict(rule_result.scores),
            reasons=dict(rule_result.reasons),
            latency_sec=round(time.perf_counter() - t0, 6),
            fallback_used=True,
            fallback_reason=llm_result.fallback_reason or rule_result.fallback_reason or "no_candidates",
        )

    rule_rank = {nodeid: idx + 1 for idx, nodeid in enumerate(rule_result.ordered_tests)}
    llm_rank = {nodeid: idx + 1 for idx, nodeid in enumerate(llm_result.ordered_tests)}
    rule_pos = {nodeid: idx for idx, nodeid in enumerate(candidates)}
    default_rank = len(all_tests) + 1

    rrf_scores: dict[str, float] = {}
    for nodeid in candidates:
        rr = rule_rank.get(nodeid, default_rank)
        lr = llm_rank.get(nodeid, default_rank)
        rrf_scores[nodeid] = (w_rule / (k + rr)) + (w_llm / (k + lr))

    fused_candidates = sorted(
        candidates,
        key=lambda t: (-rrf_scores[t], rule_pos[t]),
    )
    cand_set = set(fused_candidates)
    remainder = [t for t in all_tests if t not in cand_set]

    reasons = {
        t: f"rrf={rrf_scores[t]:.5f} (rule#{rule_rank.get(t, default_rank)}, llm#{llm_rank.get(t, default_rank)})"
        for t in fused_candidates
    }

    return PrioritizationResult(
        strategy="rrf",
        ordered_tests=fused_candidates + remainder,
        candidates=fused_candidates,
        scores={t: round(v, 6) for t, v in rrf_scores.items()},
        reasons=reasons,
        latency_sec=round(time.perf_counter() - t0, 6),
        fallback_used=False,
    )
