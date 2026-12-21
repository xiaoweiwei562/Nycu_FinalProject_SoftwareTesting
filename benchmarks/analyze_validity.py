"""Validity analysis: name-overlap control on Study 1 and paired statistics for Study 2.

Reads the stored benchmark JSON files only (no API calls) and writes
``benchmarks/results/validity_summary.json``.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import statistics
import subprocess

from scipy.stats import wilcoxon

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "benchmarks" / "results"
TOMLKIT = ROOT / "benchmarks" / "repos" / "tomlkit"


def paired(name: str, a: list[float], b: list[float], higher_is_better: bool) -> dict:
    """Paired Wilcoxon signed-rank test of strategy A against strategy B."""
    diffs = [x - y for x, y in zip(a, b)]
    sign = 1 if higher_is_better else -1
    wins = sum(1 for d in diffs if sign * d > 1e-9)
    losses = sum(1 for d in diffs if sign * d < -1e-9)
    nonzero = [d for d in diffs if abs(d) > 1e-9]
    p_val = float(wilcoxon(nonzero).pvalue) if nonzero else 1.0
    return {
        "comparison": name,
        "n": len(diffs),
        "wins": wins,
        "ties": len(diffs) - wins - losses,
        "losses": losses,
        "mean_a": round(statistics.mean(a), 6),
        "mean_b": round(statistics.mean(b), 6),
        "median_a": round(statistics.median(a), 6),
        "median_b": round(statistics.median(b), 6),
        "p_value": round(p_val, 6),
    }


def holm(tests: list[dict]) -> None:
    """Add Holm-Bonferroni adjusted p-values in place."""
    order = sorted(range(len(tests)), key=lambda i: tests[i]["p_value"])
    running = 0.0
    for pos, idx in enumerate(order):
        adjusted = min(1.0, tests[idx]["p_value"] * (len(tests) - pos))
        running = max(running, adjusted)
        tests[idx]["p_holm"] = round(running, 6)


def count_new_failing_tests(cases: list[dict]) -> dict:
    """Count failing tests whose function did not exist in the parent commit."""
    total = new = 0
    per_case = {}
    for case in cases:
        case_new = 0
        for nodeid in case["failing_tests"]:
            path, func = nodeid.replace("benchmarks/repos/tomlkit/", "").split("::", 1)
            base = re.sub(r"\[.*", "", func, flags=re.DOTALL).split("::")[-1]
            proc = subprocess.run(
                ["git", "-C", str(TOMLKIT), "show", f"{case['parent_commit']}:{path}"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            existed = proc.returncode == 0 and re.search(rf"def {re.escape(base)}\b", proc.stdout) is not None
            case_new += 0 if existed else 1
        per_case[case["case_id"]] = {"failing": len(case["failing_tests"]), "new_in_fix_commit": case_new}
        total += len(case["failing_tests"])
        new += case_new
    return {"failing_tests": total, "new_in_fix_commit": new, "per_case": per_case}


def _col(cases: list[dict], strategy: str, metric: str) -> list[float]:
    return [c["strategies"][strategy]["summary"][metric]["median"] for c in cases]


def study1() -> dict:
    main = json.loads((RES / "original_rule_llm_summary.json").read_text(encoding="utf-8"))["cases"]
    lex = json.loads((RES / "lexical_summary.json").read_text(encoding="utf-8"))["cases"]
    lex_by_id = {c["case_id"]: c for c in lex}
    cases_meta = json.loads((ROOT / "benchmarks" / "tomlkit_cases.json").read_text(encoding="utf-8"))

    claude_path = RES / "model_claude" / "llm_summary.json"
    claude_by_id = (
        {c["case_id"]: c for c in json.loads(claude_path.read_text(encoding="utf-8"))["cases"]}
        if claude_path.is_file() else {}
    )

    rows = []
    for c in main:
        lx = lex_by_id[c["case_id"]]["strategies"]["lexical"]["summary"]
        rows.append({
            "case_id": c["case_id"],
            "candidate_count": c["candidate_count"],
            "rule_rank": c["strategies"]["rule"]["summary"]["first_fail_rank"]["median"],
            "lexical_rank": lx["first_fail_rank"]["median"],
            "llm_rank": c["strategies"]["llm"]["summary"]["first_fail_rank"]["median"],
            "rule_apfd": c["strategies"]["rule"]["summary"]["apfd"]["median"],
            "lexical_apfd": lx["apfd"]["median"],
            "llm_apfd": c["strategies"]["llm"]["summary"]["apfd"]["median"],
            "lexical_ttff": lx["time_to_first_failure_sec"]["median"],
        })
        if c["case_id"] in claude_by_id:
            cl = claude_by_id[c["case_id"]]["strategies"]["llm"]
            rows[-1].update({
                "claude_rank": cl["summary"]["first_fail_rank"]["median"],
                "claude_apfd": cl["summary"]["apfd"]["median"],
                "claude_ttff": cl["summary"]["time_to_first_failure_sec"]["median"],
                "claude_fallbacks": sum(1 for m in cl["meta"] if m.get("fallback_used")),
                "claude_tokens": sum(m.get("prompt_tokens", 0) + m.get("completion_tokens", 0) for m in cl["meta"]),
                "claude_cost_usd": round(sum(m.get("cost_usd", 0.0) for m in cl["meta"]), 6),
            })
    rule_a, lex_a, llm_a = ([r[k] for r in rows] for k in ("rule_apfd", "lexical_apfd", "llm_apfd"))
    rule_r, lex_r, llm_r = ([r[k] for r in rows] for k in ("rule_rank", "lexical_rank", "llm_rank"))
    tests = [
        paired("lexical vs rule (APFD)", lex_a, rule_a, True),
        paired("llm_120b vs lexical (APFD)", llm_a, lex_a, True),
        paired("lexical vs rule (Rank)", lex_r, rule_r, False),
        paired("llm_120b vs lexical (Rank)", llm_r, lex_r, False),
    ]
    claude = None
    if claude_by_id:
        cl_a, cl_r = [r["claude_apfd"] for r in rows], [r["claude_rank"] for r in rows]
        tests += [
            paired("claude vs rule (APFD)", cl_a, rule_a, True),
            paired("claude vs lexical (APFD)", cl_a, lex_a, True),
            paired("claude vs llm_120b (APFD)", cl_a, llm_a, True),
            paired("claude vs rule (Rank)", cl_r, rule_r, False),
            paired("claude vs lexical (Rank)", cl_r, lex_r, False),
        ]
        with_cands = [r for r in rows if r["candidate_count"] > 0]
        claude = {
            "mean_apfd": round(statistics.mean(cl_a), 6),
            "median_apfd": round(statistics.median(cl_a), 6),
            "median_rank": statistics.median(cl_r),
            "median_ttff": round(statistics.median([r["claude_ttff"] for r in rows]), 4),
            "llm_calls": 3 * len(with_cands),
            "fallbacks": sum(r["claude_fallbacks"] for r in with_cands),
            "total_tokens": sum(r["claude_tokens"] for r in rows),
            "total_cost_usd": round(sum(r["claude_cost_usd"] for r in rows), 4),
        }
    return {
        "new_test_audit": count_new_failing_tests(cases_meta),
        "claude": claude,
        "cases": rows,
        "lexical_mean_apfd": round(statistics.mean(lex_a), 6),
        "lexical_median_apfd": round(statistics.median(lex_a), 6),
        "lexical_median_rank": statistics.median(lex_r),
        "lexical_median_ttff": round(statistics.median([r["lexical_ttff"] for r in rows]), 4),
        "wilcoxon_tests": tests,
    }


def study2(summary_name: str = "mutation_summary") -> dict:
    data = json.loads((RES / "mutation" / f"{summary_name}.json").read_text(encoding="utf-8"))
    cases, strategies = data["cases"], data["strategies"]
    with_cands = [c for c in cases if c["candidate_count"] > 0]

    per_strategy = {}
    for s in strategies:
        apfd, rank, top5 = _col(cases, s, "apfd"), _col(cases, s, "first_fail_rank"), _col(cases, s, "top5_fault_ratio")
        ttff = _col(cases, s, "time_to_first_failure_sec")
        metas = [m for c in with_cands for m in c["strategies"][s]["meta"]]
        per_strategy[s] = {
            "mean_apfd": round(statistics.mean(apfd), 6),
            "median_apfd": round(statistics.median(apfd), 6),
            "mean_rank": round(statistics.mean(rank), 3),
            "median_rank": statistics.median(rank),
            "rank1_cases": sum(1 for r in rank if r == 1),
            "top5_cases": sum(1 for r in rank if r <= 5),
            "mean_top5_ratio": round(statistics.mean(top5), 6),
            "median_ttff_sec": round(statistics.median(ttff), 4),
            "llm_calls": len(metas) if s.startswith("llm_") else 0,
            "fallbacks": sum(1 for m in metas if m.get("fallback_used")) if s.startswith("llm_") else 0,
            "total_tokens": sum(m.get("prompt_tokens", 0) + m.get("completion_tokens", 0) for m in metas)
            if s.startswith("llm_") else 0,
            "total_cost_usd": round(sum(m.get("cost_usd", 0.0) for m in metas), 6) if s.startswith("llm_") else 0.0,
            "median_llm_latency_sec": round(statistics.median([m["llm_latency_sec"] for m in metas]), 4)
            if s.startswith("llm_") and metas else 0.0,
        }

    def pair_block(subset: list[dict]) -> list[dict]:
        pairs = [("rule", "original"), ("lexical", "rule")]
        for s in strategies:
            if s.startswith("llm_"):
                tag = s[4:]
                pairs += [(s, "rule"), (s, "lexical"), (f"rrf_{tag}", "rule"), (f"rrf_{tag}", s)]
        if "llm_20b" in strategies and "llm_120b" in strategies:
            pairs.append(("llm_20b", "llm_120b"))
        if "llm_claude" in strategies and "llm_120b" in strategies:
            pairs.append(("llm_claude", "llm_120b"))
        tests = []
        for a, b in pairs:
            tests.append(paired(f"{a} vs {b} (APFD)", _col(subset, a, "apfd"), _col(subset, b, "apfd"), True))
        holm(tests)
        rank_tests = [
            paired(f"{a} vs {b} (Rank)", _col(subset, a, "first_fail_rank"), _col(subset, b, "first_fail_rank"), False)
            for a, b in pairs
        ]
        holm(rank_tests)
        return tests + rank_tests

    cand_counts = [c["candidate_count"] for c in cases]
    return {
        "num_cases": len(cases),
        "sampled_cases": data.get("sampled_cases", len(cases)),
        "cases_with_candidates": len(with_cands),
        "cases_with_missed_failures": sum(1 for c in cases if c["missed_failures"] > 0),
        "unstable_failing_sets": sum(1 for c in cases if not c.get("failing_set_stable", True)),
        "median_candidate_count": statistics.median(cand_counts),
        "median_failures": statistics.median([c["total_failures"] for c in cases]),
        "operators": {op: sum(1 for c in cases if c["operator"] == op) for op in sorted({c["operator"] for c in cases})},
        "per_strategy": per_strategy,
        "wilcoxon_tests": pair_block(cases),
    }


def study2_fixed_failing_set(summary_name: str = "mutation_summary") -> dict:
    """Sensitivity check: score the stored orders against the failing set fixed at discovery time.

    Executed runs can differ when a target test is order-dependent; this recomputation
    removes that effect because it never re-runs pytest.
    """
    from rtp_tool.hybrid_prioritizer import prioritize_by_rrf
    from rtp_tool.metrics import compute_apfd
    from rtp_tool.rule_prioritizer import PrioritizationResult

    mdir = RES / "mutation"
    data = json.loads((mdir / f"{summary_name}.json").read_text(encoding="utf-8"))
    strategies = data["strategies"]
    tags = [s[4:] for s in strategies if s.startswith("llm_")]
    meta = {c["case_id"]: c for c in json.loads((ROOT / "benchmarks" / "mutation_cases.json").read_text(encoding="utf-8"))["cases"]}
    all_tests = json.loads((mdir / "all_tests.json").read_text(encoding="utf-8"))
    orders = {t: json.loads((mdir / t / "orders.json").read_text(encoding="utf-8")) for t in tags}

    apfd: dict[str, list[float]] = {s: [] for s in strategies}
    order_dependent = []
    for case in data["cases"]:
        cid = case["case_id"]
        counts = {r["total_failures"] for v in case["strategies"].values() for r in v["runs"]}
        if len(counts) > 1:
            order_dependent.append({"case_id": cid, "failure_counts_seen": sorted(counts)})
        bundle = json.loads((mdir / "bundles" / f"{cid}.json").read_text(encoding="utf-8"))
        failing = set(meta[cid]["failing_tests"])
        cands = bundle["rule_candidates"]
        cand_set = set(cands)
        remainder = [t for t in all_tests if t not in cand_set]
        rule_order = cands + remainder

        def score(order: list[str]) -> float:
            return compute_apfd([i + 1 for i, t in enumerate(order) if t in failing], len(order))

        apfd["original"].append(score(all_tests))
        apfd["rule"].append(score(rule_order))
        apfd["lexical"].append(score(bundle["lexical_candidates"] + remainder))
        rule_res = PrioritizationResult(strategy="rule", ordered_tests=rule_order, candidates=cands)
        for tag in tags:
            llm_scores, rrf_scores = [], []
            for run in orders[tag][cid][:3]:
                llm_order = run["candidate_order"] + remainder
                llm_scores.append(score(llm_order))
                llm_res = PrioritizationResult(
                    strategy="llm", ordered_tests=llm_order, candidates=cands, fallback_used=run["fallback_used"]
                )
                rrf_scores.append(score(prioritize_by_rrf(rule_res, llm_res, all_tests, k=60).ordered_tests))
            apfd[f"llm_{tag}"].append(statistics.median(llm_scores))
            apfd[f"rrf_{tag}"].append(statistics.median(rrf_scores))

    pairs = [("rule", "original"), ("lexical", "rule")]
    for tag in tags:
        pairs += [(f"llm_{tag}", "rule"), (f"llm_{tag}", "lexical"), (f"rrf_{tag}", "rule")]
    tests = [paired(f"{a} vs {b} (APFD)", apfd[a], apfd[b], True) for a, b in pairs]
    holm(tests)
    return {
        "num_cases": len(data["cases"]),
        "order_dependent_cases": order_dependent,
        "mean_apfd": {s: round(statistics.mean(v), 6) for s, v in apfd.items()},
        "wilcoxon_tests": tests,
    }


def main() -> int:
    summary = {"study1_fix_commit_replay": study1(), "study2_seeded_regressions": study2()}
    summary["study2_fixed_failing_set"] = study2_fixed_failing_set()
    if (RES / "mutation" / "mutation_summary_claude40.json").is_file():
        summary["study2_claude_all_sampled"] = study2("mutation_summary_claude40")
    out_path = RES / "validity_summary.json"
    out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    s1, s2 = summary["study1_fix_commit_replay"], summary["study2_seeded_regressions"]
    audit = s1["new_test_audit"]
    print(f"Study 1: {audit['new_in_fix_commit']}/{audit['failing_tests']} failing tests were added by the fix commit")
    print(f"  lexical mean APFD={s1['lexical_mean_apfd']:.4f}, median rank={s1['lexical_median_rank']}")
    for t in s1["wilcoxon_tests"]:
        print(f"  {t['comparison']:<30} W/T/L={t['wins']}/{t['ties']}/{t['losses']} p={t['p_value']:.4f}")
    print(f"Study 2: n={s2['num_cases']} seeded regressions, median candidates={s2['median_candidate_count']}")
    for name, st in s2["per_strategy"].items():
        print(
            f"  {name:<10} mean_apfd={st['mean_apfd']:.4f} med_rank={st['median_rank']:<6} mean_rank={st['mean_rank']:<8} "
            f"rank1={st['rank1_cases']:<3} top5={st['top5_cases']:<3} fb={st['fallbacks']}/{st['llm_calls']}"
        )
    for t in s2["wilcoxon_tests"]:
        print(
            f"  {t['comparison']:<32} W/T/L={t['wins']}/{t['ties']}/{t['losses']} "
            f"mean={t['mean_a']:.4f} vs {t['mean_b']:.4f} p={t['p_value']:.4f} holm={t['p_holm']:.4f}"
        )
    extra = summary.get("study2_claude_all_sampled")
    if extra:
        print(f"Study 2 (Claude on all {extra['num_cases']} sampled mutants):")
        for name, st in extra["per_strategy"].items():
            print(f"  {name:<11} mean_apfd={st['mean_apfd']:.4f} med_rank={st['median_rank']:<6} mean_rank={st['mean_rank']:<8} "
                  f"rank1={st['rank1_cases']:<3} top5={st['top5_cases']:<3} fb={st['fallbacks']}/{st['llm_calls']}")
        for t in extra["wilcoxon_tests"]:
            if "(APFD)" in t["comparison"]:
                print(f"  {t['comparison']:<32} W/T/L={t['wins']}/{t['ties']}/{t['losses']} p={t['p_value']:.4f} holm={t['p_holm']:.4f}")
    fx = summary["study2_fixed_failing_set"]
    print(f"Study 2 sensitivity (failing set fixed at discovery); order-dependent cases: {fx['order_dependent_cases']}")
    for t in fx["wilcoxon_tests"]:
        print(f"  {t['comparison']:<32} W/T/L={t['wins']}/{t['ties']}/{t['losses']} p={t['p_value']:.4f} holm={t['p_holm']:.4f}")
    if s1.get("claude"):
        print(f"Study 1 Claude: {s1['claude']}")
    print(f"Saved {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
