"""Compute Wilcoxon signed-rank tests, Hybrid RRF evaluation, and 20B vs 120B comparison."""

from __future__ import annotations

import glob
import json
from pathlib import Path
import statistics
import subprocess

from scipy.stats import wilcoxon

from rtp_tool.coverage_mapper import build_coverage_map
from rtp_tool.diff_parser import get_git_diff, parse_unified_diff
from rtp_tool.hybrid_prioritizer import prioritize_by_rrf
from rtp_tool.llm_prioritizer import select_prompt_candidates, validate_and_parse_response
from rtp_tool.metrics import compute_apfd
from rtp_tool.pytest_runner import collect_tests
from rtp_tool.rule_prioritizer import PrioritizationResult, prioritize_by_rule


REPO_ROOT = Path(__file__).resolve().parent.parent
TOMLKIT_REPO = REPO_ROOT / "benchmarks" / "repos" / "tomlkit"


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=check,
    )


def _paired_test(name: str, a: list[float], b: list[float], higher_is_better: bool = True) -> dict:
    """Compare strategy A vs baseline B using paired Wilcoxon signed-rank test."""
    diffs = [x - y for x, y in zip(a, b)]
    if higher_is_better:
        wins = sum(1 for d in diffs if d > 1e-9)
        losses = sum(1 for d in diffs if d < -1e-9)
    else:
        wins = sum(1 for d in diffs if d < -1e-9)
        losses = sum(1 for d in diffs if d > 1e-9)
    ties = len(diffs) - wins - losses
    nonzero = [d for d in diffs if abs(d) > 1e-9]
    if len(nonzero) == 0:
        stat, p_val = 0.0, 1.0
    else:
        res = wilcoxon(nonzero)
        stat, p_val = float(res.statistic), float(res.pvalue)
    return {
        "comparison": name,
        "higher_is_better": higher_is_better,
        "mean_a": round(statistics.mean(a), 6),
        "mean_b": round(statistics.mean(b), 6),
        "median_a": round(statistics.median(a), 6),
        "median_b": round(statistics.median(b), 6),
        "wins": wins,
        "ties": ties,
        "losses": losses,
        "wilcoxon_stat": round(stat, 4),
        "p_value": round(p_val, 6),
    }


def evaluate_rrf_from_logs(cases_meta: list[dict], audit_root: Path) -> dict[str, dict]:
    """Reconstruct exact LLM-120B rankings from audit logs and score Hybrid RRF (no API calls)."""
    orig_ref = _git(TOMLKIT_REPO, "rev-parse", "HEAD").stdout.strip()
    rrf_results: dict[str, dict] = {}

    try:
        for case in cases_meta:
            cid = case["case_id"]
            sha = case["commit"]
            parent = case["parent_commit"]
            p_args = list(case.get("pytest_args", []))
            failing_set = set(case["failing_tests"])

            _git(TOMLKIT_REPO, "checkout", "-f", sha)
            _git(TOMLKIT_REPO, "clean", "-fd")
            cov_map = build_coverage_map(TOMLKIT_REPO, source_dir="tomlkit", pytest_args=p_args)

            _git(TOMLKIT_REPO, "checkout", parent, "--", "tomlkit/")
            _git(TOMLKIT_REPO, "reset", "HEAD", "--", "tomlkit/")
            diff = parse_unified_diff(get_git_diff(TOMLKIT_REPO, pathspecs=["tomlkit/"]))
            all_tests = collect_tests(TOMLKIT_REPO, pytest_args=p_args)
            rule_res = prioritize_by_rule(diff, cov_map, all_tests)

            log_files = sorted(glob.glob(str(audit_root / cid / "*.json")))
            if not rule_res.candidates or not log_files:
                fail_ranks = [i + 1 for i, t in enumerate(rule_res.ordered_tests) if t in failing_set]
                rrf_results[cid] = {
                    "first_fail_rank_median": float(min(fail_ranks)),
                    "apfd_median": float(compute_apfd(fail_ranks, len(all_tests))),
                    "top5_ratio_median": sum(1 for r in fail_ranks if r <= 5) / len(fail_ranks),
                    "fallback_used": True,
                    "runs": [],
                }
                continue

            prompt_cands = select_prompt_candidates(diff, rule_res.candidates, max_count=120)
            run_ranks, run_apfds, run_top5 = [], [], []
            for lf in log_files:
                log_data = json.loads(Path(lf).read_text(encoding="utf-8"))
                if log_data.get("fallback_used"):
                    fused = rule_res
                else:
                    llm_order, llm_reasons = validate_and_parse_response(
                        raw_text=log_data["raw_response"],
                        allowed_candidates=prompt_cands,
                        all_candidates_rule_order=rule_res.candidates,
                        all_tests=all_tests,
                    )
                    llm_res = PrioritizationResult(
                        strategy="llm",
                        ordered_tests=llm_order,
                        candidates=list(rule_res.candidates),
                        reasons=llm_reasons,
                        fallback_used=False,
                    )
                    fused = prioritize_by_rrf(rule_res, llm_res, all_tests, k=60)

                f_ranks = [i + 1 for i, t in enumerate(fused.ordered_tests) if t in failing_set]
                run_ranks.append(min(f_ranks))
                run_apfds.append(float(compute_apfd(f_ranks, len(all_tests))))
                run_top5.append(sum(1 for r in f_ranks if r <= 5) / len(f_ranks))

            rrf_results[cid] = {
                "first_fail_rank_median": round(float(statistics.median(run_ranks)), 2),
                "apfd_median": round(float(statistics.median(run_apfds)), 6),
                "top5_ratio_median": round(float(statistics.median(run_top5)), 6),
                "fallback_used": False,
                "runs": [
                    {"first_fail_rank": r, "apfd": round(a, 6), "top5_ratio": round(t, 6)}
                    for r, a, t in zip(run_ranks, run_apfds, run_top5)
                ],
            }
            print(
                f"  [rrf] {cid}: rank={rrf_results[cid]['first_fail_rank_median']:.0f}, "
                f"apfd={rrf_results[cid]['apfd_median']:.4f}, top5={rrf_results[cid]['top5_ratio_median']:.2f}",
                flush=True,
            )
    finally:
        _git(TOMLKIT_REPO, "checkout", "-f", orig_ref, check=False)
        _git(TOMLKIT_REPO, "clean", "-fd", check=False)

    return rrf_results


def main() -> int:
    res_dir = REPO_ROOT / "benchmarks" / "results"
    main_data = json.loads((res_dir / "original_rule_llm_summary.json").read_text(encoding="utf-8"))
    b20_path = res_dir / "model_20b" / "llm_summary.json"
    b20_data = json.loads(b20_path.read_text(encoding="utf-8")) if b20_path.is_file() else None
    cases_meta = json.loads((REPO_ROOT / "benchmarks" / "tomlkit_cases.json").read_text(encoding="utf-8"))

    audit_root = res_dir / "llm_audit"
    no_reply = [c["case_id"] for c in main_data["cases"] if c["candidate_count"] and not list((audit_root / c["case_id"]).glob("*.json"))]
    if no_reply:
        # Without the replies every case would quietly score as "rule" and overwrite the stored summary.
        print(f"No saved LLM replies in {audit_root} for: {', '.join(no_reply)}")
        print("The replies are not in the public repository. Re-run Study 1 with gpt-oss-120b first (see README).")
        print("Nothing was changed; the published numbers are in benchmarks/results/stats_rrf_20b_summary.json.")
        return 2

    print("Evaluating Hybrid RRF (Rule + LLM-120B) across 12 cases...")
    rrf_map = evaluate_rrf_from_logs(cases_meta, audit_root)

    orig_apfd, rule_apfd, l120_apfd, rrf_apfd = [], [], [], []
    orig_rk, rule_rk, l120_rk, rrf_rk = [], [], [], []
    l20_apfd, l20_rk, l20_ttff = [], [], []
    l120_ttff = []
    l20_by_id = {c["case_id"]: c for c in b20_data["cases"]} if b20_data else {}
    l20_tokens, l20_cost, l20_fb = 0, 0.0, 0

    case_rows = []
    for c in main_data["cases"]:
        cid = c["case_id"]
        o = c["strategies"]["original"]["summary"]
        r = c["strategies"]["rule"]["summary"]
        l = c["strategies"]["llm"]["summary"]
        rrf = rrf_map[cid]

        orig_apfd.append(o["apfd"]["median"])
        rule_apfd.append(r["apfd"]["median"])
        l120_apfd.append(l["apfd"]["median"])
        rrf_apfd.append(rrf["apfd_median"])
        orig_rk.append(o["first_fail_rank"]["median"])
        rule_rk.append(r["first_fail_rank"]["median"])
        l120_rk.append(l["first_fail_rank"]["median"])
        rrf_rk.append(rrf["first_fail_rank_median"])
        l120_ttff.append(l["time_to_first_failure_sec"]["median"])

        row = {
            "case_id": cid,
            "original_rank": o["first_fail_rank"]["median"],
            "original_apfd": o["apfd"]["median"],
            "rule_rank": r["first_fail_rank"]["median"],
            "rule_apfd": r["apfd"]["median"],
            "rule_ttff": r["time_to_first_failure_sec"]["median"],
            "llm_120b_rank": l["first_fail_rank"]["median"],
            "llm_120b_apfd": l["apfd"]["median"],
            "llm_120b_ttff": l["time_to_first_failure_sec"]["median"],
            "llm_120b_top5": l["top5_fault_ratio"]["median"],
            "rrf_rank": rrf["first_fail_rank_median"],
            "rrf_apfd": rrf["apfd_median"],
            "rrf_top5": rrf["top5_ratio_median"],
        }
        if cid in l20_by_id:
            l2 = l20_by_id[cid]["strategies"]["llm"]
            s2 = l2["summary"]
            m2 = l2["meta"]
            fb2 = sum(1 for m in m2 if m.get("fallback_used"))
            tok2 = sum(m.get("prompt_tokens", 0) + m.get("completion_tokens", 0) for m in m2)
            cost2 = sum(m.get("cost_usd", 0.0) for m in m2)
            l20_fb += fb2
            l20_tokens += tok2
            l20_cost += cost2
            l20_apfd.append(s2["apfd"]["median"])
            l20_rk.append(s2["first_fail_rank"]["median"])
            l20_ttff.append(s2["time_to_first_failure_sec"]["median"])
            row.update({
                "llm_20b_rank": s2["first_fail_rank"]["median"],
                "llm_20b_apfd": s2["apfd"]["median"],
                "llm_20b_ttff": s2["time_to_first_failure_sec"]["median"],
                "llm_20b_top5": s2["top5_fault_ratio"]["median"],
                "llm_20b_fb": fb2,
                "llm_20b_tokens": tok2,
            })
        case_rows.append(row)

    stats_tests = [
        _paired_test("rule vs original (APFD)", rule_apfd, orig_apfd, higher_is_better=True),
        _paired_test("llm_120b vs original (APFD)", l120_apfd, orig_apfd, higher_is_better=True),
        _paired_test("llm_120b vs rule (APFD)", l120_apfd, rule_apfd, higher_is_better=True),
        _paired_test("rrf vs rule (APFD)", rrf_apfd, rule_apfd, higher_is_better=True),
        _paired_test("rrf vs llm_120b (APFD)", rrf_apfd, l120_apfd, higher_is_better=True),
        _paired_test("rrf vs original (APFD)", rrf_apfd, orig_apfd, higher_is_better=True),
        _paired_test("rule vs original (Rank)", rule_rk, orig_rk, higher_is_better=False),
        _paired_test("llm_120b vs rule (Rank)", l120_rk, rule_rk, higher_is_better=False),
        _paired_test("rrf vs rule (Rank)", rrf_rk, rule_rk, higher_is_better=False),
    ]
    if l20_apfd:
        stats_tests.extend([
            _paired_test("llm_20b vs rule (APFD)", l20_apfd, rule_apfd, higher_is_better=True),
            _paired_test("llm_20b vs llm_120b (APFD)", l20_apfd, l120_apfd, higher_is_better=True),
            _paired_test("llm_20b vs llm_120b (TTFF)", l20_ttff, l120_ttff, higher_is_better=False),
        ])

    summary = {
        "cases": case_rows,
        "wilcoxon_tests": stats_tests,
        "model_20b_totals": {
            "total_tokens": l20_tokens,
            "total_cost_usd": round(l20_cost, 6),
            "total_fallbacks_of_36": l20_fb,
            "median_ttff_sec": round(statistics.median(l20_ttff), 4) if l20_ttff else None,
            "mean_apfd": round(statistics.mean(l20_apfd), 6) if l20_apfd else None,
            "median_rank": round(statistics.median(l20_rk), 2) if l20_rk else None,
        },
        "rrf_totals": {
            "mean_apfd": round(statistics.mean(rrf_apfd), 6),
            "median_apfd": round(statistics.median(rrf_apfd), 6),
            "median_rank": round(statistics.median(rrf_rk), 2),
        },
    }
    out_path = res_dir / "stats_rrf_20b_summary.json"
    out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n=== Wilcoxon Signed-Rank Tests (n=12 cases) ===")
    for t in stats_tests:
        print(
            f"  {t['comparison']:<30} W/T/L={t['wins']}/{t['ties']}/{t['losses']}  "
            f"mean={t['mean_a']:.4f} vs {t['mean_b']:.4f}  p={t['p_value']:.4f}"
        )
    print("\n=== Overall Means / Medians ===")
    print(f"  original : mean_apfd={statistics.mean(orig_apfd):.4f}, med_rank={statistics.median(orig_rk):.1f}")
    print(f"  rule     : mean_apfd={statistics.mean(rule_apfd):.4f}, med_rank={statistics.median(rule_rk):.1f}")
    if l20_apfd:
        print(f"  llm_20b  : mean_apfd={statistics.mean(l20_apfd):.4f}, med_rank={statistics.median(l20_rk):.1f}, med_ttff={statistics.median(l20_ttff):.3f}s, fb={l20_fb}/36, tokens={l20_tokens}")
    print(f"  llm_120b : mean_apfd={statistics.mean(l120_apfd):.4f}, med_rank={statistics.median(l120_rk):.1f}, med_ttff={statistics.median(l120_ttff):.3f}s")
    print(f"  rrf      : mean_apfd={statistics.mean(rrf_apfd):.4f}, med_rank={statistics.median(rrf_rk):.1f}")
    print(f"\nSaved {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
