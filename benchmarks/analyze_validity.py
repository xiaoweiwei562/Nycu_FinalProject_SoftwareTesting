"""Validity analysis: name-overlap control on Study 1 and paired statistics for Study 2.

Reads the stored benchmark JSON files only (no API calls) and writes
``benchmarks/results/validity_summary.json``.
"""

from __future__ import annotations

import ast
from fractions import Fraction
import json
from pathlib import Path
import re
import statistics
import subprocess

from scipy.stats import wilcoxon

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "benchmarks" / "results"
TOMLKIT = ROOT / "benchmarks" / "repos" / "tomlkit"


def paired(name: str, a: list, b: list, higher_is_better: bool) -> dict:
    """Paired Wilcoxon signed-rank test of strategy A against strategy B.

    ``a`` and ``b`` may hold Fractions. Differences are taken exactly before the
    test, so values that are really equal stay tied instead of being split by
    6-decimal rounding.
    """
    diffs = [x - y for x, y in zip(a, b)]
    sign = 1 if higher_is_better else -1
    wins = sum(1 for d in diffs if sign * d > 0)
    losses = sum(1 for d in diffs if sign * d < 0)
    nonzero = [float(d) for d in diffs if d != 0]
    p_val = float(wilcoxon(nonzero).pvalue) if nonzero else 1.0
    fa, fb = [float(x) for x in a], [float(x) for x in b]
    return {
        "comparison": name,
        "n": len(diffs),
        "wins": wins,
        "ties": len(diffs) - wins - losses,
        "losses": losses,
        "mean_a": round(statistics.mean(fa), 6),
        "mean_b": round(statistics.mean(fb), 6),
        "median_a": round(statistics.median(fa), 6),
        "median_b": round(statistics.median(fb), 6),
        "p_value": round(p_val, 6),
    }


def exact_apfd(fail_ranks: list[int], total_tests: int) -> Fraction:
    """APFD as an exact fraction (same formula as rtp_tool.metrics.compute_apfd)."""
    n, m = total_tests, len(fail_ranks)
    return 1 - Fraction(sum(fail_ranks), n * m) + Fraction(1, 2 * n)


def _run_apfd(run: dict) -> Fraction:
    """Recover the exact APFD of a stored run from its 6-decimal value."""
    n, m = run["total_tests"], run["total_failures"]
    rank_sum = round((1 + Fraction(1, 2 * n) - Fraction(str(run["apfd"]))) * n * m)
    return 1 - Fraction(rank_sum, n * m) + Fraction(1, 2 * n)


def _col_apfd(cases: list[dict], strategy: str) -> list[Fraction]:
    """Exact per-case APFD: median over the stored runs of one strategy."""
    return [statistics.median([_run_apfd(r) for r in c["strategies"][strategy]["runs"]]) for c in cases]


def _apfd_pairs(strategies: list[str]) -> list[tuple[str, str]]:
    """The APFD comparison family; Holm is always applied over this whole list."""
    pairs = [("rule", "original"), ("lexical", "rule")]
    for s in strategies:
        if s.startswith("llm_"):
            tag = s[4:]
            pairs += [(s, "rule"), (s, "lexical"), (f"rrf_{tag}", "rule"), (f"rrf_{tag}", s)]
    if "llm_20b" in strategies and "llm_120b" in strategies:
        pairs.append(("llm_20b", "llm_120b"))
    if "llm_claude" in strategies and "llm_120b" in strategies:
        pairs.append(("llm_claude", "llm_120b"))
    return pairs


def _baseline_tests(apfd: dict[str, list], rank: dict[str, list] | None = None) -> list[dict]:
    """Compare the additional-coverage baseline with rule, and every LLM with that baseline.

    The baseline was added after the other results were known, so these tests form
    their own Holm family and leave the earlier one unchanged.
    """
    pairs = [("additional", "rule")] + [(s, "additional") for s in apfd if s.startswith("llm_")]
    tests = [paired(f"{a} vs {b} (APFD)", apfd[a], apfd[b], True) for a, b in pairs]
    holm(tests)
    if rank is not None:
        tests += [paired(f"{a} vs {b} (Rank)", rank[a], rank[b], False) for a, b in pairs]
    return tests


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


def _random_candidates_study1(main: list[dict], cases_meta: list[dict], rule_apfd: list) -> dict:
    """Expected APFD of a random candidate order; every failing test of Study 1 is a candidate, or none is (#07)."""
    expected = []
    for case, meta, rule in zip(main, cases_meta, rule_apfd):
        n, count = case["total_tests"], case["candidate_count"]
        assert case["case_id"] == meta["case_id"]
        expected.append(1 - Fraction(count + 1, 2 * n) + Fraction(1, 2 * n) if count else rule)
    return {
        "mean_apfd": round(float(statistics.mean(expected)), 6),
        "rule_vs_random": paired("rule vs random_expected (APFD)", rule_apfd, expected, True),
    }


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
    rule_a, llm_a = _col_apfd(main, "rule"), _col_apfd(main, "llm")
    lex_a = _col_apfd([lex_by_id[c["case_id"]] for c in main], "lexical")
    rule_r, lex_r, llm_r = ([r[k] for r in rows] for k in ("rule_rank", "lexical_rank", "llm_rank"))
    tests = [
        paired("lexical vs rule (APFD)", lex_a, rule_a, True),
        paired("llm_120b vs lexical (APFD)", llm_a, lex_a, True),
        paired("lexical vs rule (Rank)", lex_r, rule_r, False),
        paired("llm_120b vs lexical (Rank)", llm_r, lex_r, False),
    ]
    add = json.loads((RES / "additional_summary.json").read_text(encoding="utf-8"))["cases"]
    add_by_id = {c["case_id"]: c for c in add}
    add_a = _col_apfd([add_by_id[c["case_id"]] for c in main], "additional")
    add_r = _col([add_by_id[c["case_id"]] for c in main], "additional", "first_fail_rank")
    for row, value in zip(rows, add_r):
        row["additional_rank"] = value
    first_tests = {"rule": (rule_a, rule_r), "additional": (add_a, add_r), "llm_120b": (llm_a, llm_r)}
    claude = None
    if claude_by_id:
        cl_a = _col_apfd([claude_by_id[c["case_id"]] for c in main], "llm")
        cl_r = [r["claude_rank"] for r in rows]
        tests += [
            paired("claude vs rule (APFD)", cl_a, rule_a, True),
            paired("claude vs lexical (APFD)", cl_a, lex_a, True),
            paired("claude vs llm_120b (APFD)", cl_a, llm_a, True),
            paired("claude vs rule (Rank)", cl_r, rule_r, False),
            paired("claude vs lexical (Rank)", cl_r, lex_r, False),
        ]
        with_cands = [r for r in rows if r["candidate_count"] > 0]
        first_tests["llm_claude"] = (cl_a, cl_r)
        claude = {
            "mean_apfd": round(float(statistics.mean(cl_a)), 6),
            "median_apfd": round(float(statistics.median(cl_a)), 6),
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
        "lexical_mean_apfd": round(float(statistics.mean(lex_a)), 6),
        "lexical_median_apfd": round(float(statistics.median(lex_a)), 6),
        "lexical_median_rank": statistics.median(lex_r),
        "lexical_median_ttff": round(statistics.median([r["lexical_ttff"] for r in rows]), 4),
        "additional_mean_apfd": round(float(statistics.mean(add_a)), 6),
        "additional_median_rank": statistics.median(add_r),
        "random_candidates": _random_candidates_study1(main, cases_meta, rule_a),
        "wilcoxon_tests": tests,
        "baseline_tests": _baseline_tests(
            {k: v[0] for k, v in first_tests.items()}, {k: v[1] for k, v in first_tests.items()}
        ),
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

    pairs = _apfd_pairs(strategies)
    apfd_tests = [paired(f"{a} vs {b} (APFD)", _col_apfd(cases, a), _col_apfd(cases, b), True) for a, b in pairs]
    holm(apfd_tests)
    rank_tests = [
        paired(f"{a} vs {b} (Rank)", _col(cases, a, "first_fail_rank"), _col(cases, b, "first_fail_rank"), False)
        for a, b in pairs
    ]
    holm(rank_tests)
    order_dependent = [
        c["case_id"] for c in cases
        if len({r["total_failures"] for v in c["strategies"].values() for r in v["runs"]}) > 1
    ]

    cand_counts = [c["candidate_count"] for c in cases]
    return {
        "num_cases": len(cases),
        "sampled_cases": data.get("sampled_cases", len(cases)),
        "cases_with_candidates": len(with_cands),
        "cases_with_missed_failures": sum(1 for c in cases if c["missed_failures"] > 0),
        "order_dependent_cases": order_dependent,
        "apfd_comparisons": len(pairs),
        "median_candidate_count": statistics.median(cand_counts),
        "median_failures": statistics.median([c["total_failures"] for c in cases]),
        "operators": {op: sum(1 for c in cases if c["operator"] == op) for op in sorted({c["operator"] for c in cases})},
        "per_strategy": per_strategy,
        "wilcoxon_tests": apfd_tests + rank_tests,
        "baseline_tests": _baseline_tests(
            {s: _col_apfd(cases, s) for s in strategies}, {s: _col(cases, s, "first_fail_rank") for s in strategies}
        ),
    }


def _enclosing_functions(cases: list[dict], base_commit: str) -> dict[str, str]:
    """Map each mutant to ``file::qualified function`` at the base commit (read-only git show)."""
    trees: dict[str, ast.AST] = {}
    out = {}
    for case in cases:
        rel = case["rel_file"]
        if rel not in trees:
            src = subprocess.run(
                ["git", "-C", str(TOMLKIT), "show", f"{base_commit}:{rel}"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
            ).stdout
            trees[rel] = ast.parse(src)
        best, best_span = "<module>", None

        def visit(node: ast.AST, prefix: str) -> None:
            nonlocal best, best_span
            for child in ast.iter_child_nodes(node):
                name = prefix
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    name = f"{prefix}.{child.name}" if prefix else child.name
                    if not isinstance(child, ast.ClassDef) and child.lineno <= case["lineno"] <= child.end_lineno:
                        span = child.end_lineno - child.lineno
                        if best_span is None or span <= best_span:
                            best, best_span = name, span
                visit(child, name)

        visit(trees[rel], "")
        out[case["case_id"]] = f"{rel}::{best}"
    return out


def study2_robustness(summary_name: str = "mutation_summary") -> dict:
    """Checks that do not re-run pytest: fixed failing set, random-order baseline,
    hunk-aware name control and function-level clustering."""
    from rtp_tool.hybrid_prioritizer import prioritize_by_rrf
    from rtp_tool.lexical_prioritizer import name_overlap_score
    from rtp_tool.llm_prioritizer import _IDENT_RE, _STOP_WORDS, _extract_diff_keywords
    from rtp_tool.rule_prioritizer import PrioritizationResult

    mdir = RES / "mutation"
    data = json.loads((mdir / f"{summary_name}.json").read_text(encoding="utf-8"))
    strategies, cases = data["strategies"], data["cases"]
    tags = [s[4:] for s in strategies if s.startswith("llm_")]
    cases_file = json.loads((ROOT / "benchmarks" / "mutation_cases.json").read_text(encoding="utf-8"))
    meta = {c["case_id"]: c for c in cases_file["cases"]}
    all_tests = json.loads((mdir / "all_tests.json").read_text(encoding="utf-8"))
    orders = {t: json.loads((mdir / t / "orders.json").read_text(encoding="utf-8")) for t in tags}
    n = len(all_tests)

    apfd: dict[str, list[Fraction]] = {s: [] for s in [*strategies, "random_expected", "lexical_hunk"]}
    rank: dict[str, list[float]] = {
        s: [] for s in ["rule", "additional", "lexical", "lexical_hunk", *[f"llm_{t}" for t in tags]]
    }
    movable = []
    for case in cases:
        cid = case["case_id"]
        bundle = json.loads((mdir / "bundles" / f"{cid}.json").read_text(encoding="utf-8"))
        failing = set(meta[cid]["failing_tests"])
        cands = bundle["rule_candidates"]
        cand_set = set(cands)
        remainder = [t for t in all_tests if t not in cand_set]
        rule_order = cands + remainder

        def ranks(order: list[str]) -> list[int]:
            return [i + 1 for i, t in enumerate(order) if t in failing]

        def score(order: list[str]) -> Fraction:
            return exact_apfd(ranks(order), n)

        apfd["original"].append(score(all_tests))
        apfd["rule"].append(score(rule_order))
        rank["rule"].append(min(ranks(rule_order)))
        add_order = bundle["additional_candidates"] + remainder
        apfd["additional"].append(score(add_order))
        rank["additional"].append(min(ranks(add_order)))
        lex_order = bundle["lexical_candidates"] + remainder
        apfd["lexical"].append(score(lex_order))
        rank["lexical"].append(min(ranks(lex_order)))

        # Name control that also reads the function name in the @@ hunk header (the LLM prompt shows it).
        keywords = _extract_diff_keywords(bundle["raw_diff"])
        for line in bundle["raw_diff"].splitlines():
            if line.startswith("@@") and line.count("@@") >= 2:
                for tok in _IDENT_RE.findall(line.split("@@", 2)[2]):
                    low = tok.lower()
                    keywords.update(x for x in [low, *low.split("_")] if len(x) >= 3 and x not in _STOP_WORDS)
        pos = {t: i for i, t in enumerate(cands)}
        hunk_order = sorted(cands, key=lambda t: (-name_overlap_score(t, keywords), pos[t])) + remainder
        apfd["lexical_hunk"].append(score(hunk_order))
        rank["lexical_hunk"].append(min(ranks(hunk_order)))

        # Expected APFD when the candidates are shuffled uniformly at random.
        c_count = len(cands)
        in_cands = [t for t in failing if t in cand_set]
        fixed = [r for r, t in zip(range(c_count + 1, n + 1), remainder) if t in failing]
        expected_sum = Fraction(c_count + 1, 2) * len(in_cands) + sum(fixed)
        apfd["random_expected"].append(1 - expected_sum / (n * len(failing)) + Fraction(1, 2 * n))
        movable.append(0 < len(in_cands) < c_count)

        rule_res = PrioritizationResult(strategy="rule", ordered_tests=rule_order, candidates=cands)
        for tag in tags:
            llm_scores, rrf_scores, llm_ranks = [], [], []
            for run in orders[tag][cid][:3]:
                llm_order = run["candidate_order"] + remainder
                llm_scores.append(score(llm_order))
                llm_ranks.append(min(ranks(llm_order)))
                llm_res = PrioritizationResult(
                    strategy="llm", ordered_tests=llm_order, candidates=cands, fallback_used=run["fallback_used"]
                )
                rrf_scores.append(score(prioritize_by_rrf(rule_res, llm_res, all_tests, k=60).ordered_tests))
            apfd[f"llm_{tag}"].append(statistics.median(llm_scores))
            apfd[f"rrf_{tag}"].append(statistics.median(rrf_scores))
            rank[f"llm_{tag}"].append(statistics.median(llm_ranks))

    fixed_tests = [paired(f"{a} vs {b} (APFD)", apfd[a], apfd[b], True) for a, b in _apfd_pairs(strategies)]
    holm(fixed_tests)

    extra_pairs = [("rule", "random_expected"), ("lexical", "random_expected"), ("lexical_hunk", "rule")]
    for tag in tags:
        extra_pairs += [(f"llm_{tag}", "random_expected"), (f"llm_{tag}", "lexical_hunk")]
    extra_tests = [paired(f"{a} vs {b} (APFD)", apfd[a], apfd[b], True) for a, b in extra_pairs]

    # Function-level clustering on the executed runs: average the mutants that share a function.
    functions = _enclosing_functions([meta[c["case_id"]] for c in cases], cases_file["base_commit"])
    groups: dict[str, list[int]] = {}
    for idx, case in enumerate(cases):
        groups.setdefault(functions[case["case_id"]], []).append(idx)
    executed = {s: _col_apfd(cases, s) for s in strategies}
    clustered = {s: [sum(executed[s][i] for i in idxs) / len(idxs) for idxs in groups.values()] for s in strategies}
    cluster_tests = [paired(f"{a} vs {b} (APFD)", clustered[a], clustered[b], True) for a, b in _apfd_pairs(strategies)]
    holm(cluster_tests)

    # Does the verdict on each LLM depend on how it is computed? Metric x unit, always with the fixed failing list.
    def by_function(values: list) -> list:
        return [sum(Fraction(values[i]) for i in idxs) / len(idxs) for idxs in groups.values()]

    verdict_grid = []
    for tag in tags:
        for other in ("rule", "additional"):
            for metric, table, higher in (("APFD", apfd, True), ("Rank", rank, False)):
                a, b = table[f"llm_{tag}"], table[other]
                name = f"llm_{tag} vs {other} ({metric})"
                verdict_grid.append({"unit": "mutant", **paired(name, a, b, higher)})
                verdict_grid.append({"unit": "function", **paired(name, by_function(a), by_function(b), higher)})

    def wtl(a: list, b: list, keep: list[bool]) -> dict:
        d = [x - y for x, y, k in zip(a, b, keep) if k]
        return {"n": len(d), "wins": sum(x > 0 for x in d), "ties": sum(x == 0 for x in d), "losses": sum(x < 0 for x in d)}

    lexical_effect = {
        "cases_where_lexical_changes_first_fail_rank": sum(a != b for a, b in zip(rank["lexical"], rank["rule"])),
    }
    movable_breakdown = {}
    for tag in tags:
        s_llm = f"llm_{tag}"
        wins = [x > y for x, y in zip(executed[s_llm], executed["rule"])]
        gain = [x - y for x, y in zip(executed[s_llm], executed["rule"])]
        lex_gain = [x - y for x, y in zip(executed["lexical"], executed["rule"])]
        both = [w and lg > 0 for w, lg in zip(wins, lex_gain)]
        total_gain = sum(g for g, w in zip(gain, wins) if w)
        lexical_effect[s_llm] = {
            "llm_wins_vs_rule": sum(wins),
            "of_which_lexical_also_beats_rule": sum(both),
            "share_of_llm_apfd_gain_in_those_cases": round(float(sum(g for g, k in zip(gain, both) if k) / total_gain), 4)
            if total_gain else 0.0,
        }
        movable_breakdown[s_llm] = {
            "order_can_matter": wtl(executed[s_llm], executed["rule"], movable),
            "order_cannot_matter": wtl(executed[s_llm], executed["rule"], [not k for k in movable]),
        }

    return {
        "num_cases": len(cases),
        "fixed_failing_set": {
            "mean_apfd": {s: round(float(statistics.mean(v)), 6) for s, v in apfd.items()},
            "apfd_comparisons": len(fixed_tests),
            "wilcoxon_tests": fixed_tests,
            "extra_tests_unadjusted": extra_tests,
            "baseline_tests": _baseline_tests({s: apfd[s] for s in strategies}),
        },
        "verdict_grid_unadjusted": verdict_grid,
        "function_clusters": {
            "num_functions": len(groups),
            "largest_clusters": sorted(((k, len(v)) for k, v in groups.items() if len(v) > 1), key=lambda kv: -kv[1]),
            "mean_apfd": {s: round(float(statistics.mean(v)), 6) for s, v in clustered.items()},
            "wilcoxon_tests": cluster_tests,
        },
        "lexical_effect": lexical_effect,
        "movable_breakdown": movable_breakdown,
    }


def _show(tests: list[dict], only: str = "(APFD)") -> None:
    for t in tests:
        if only in t["comparison"]:
            holm_txt = f" holm={t['p_holm']:.4f}" if "p_holm" in t else ""
            print(f"  {t['comparison']:<38} W/T/L={t['wins']}/{t['ties']}/{t['losses']} "
                  f"mean={t['mean_a']:.4f} vs {t['mean_b']:.4f} p={t['p_value']:.4f}{holm_txt}")


def main() -> int:
    summary = {"study1_fix_commit_replay": study1(), "study2_seeded_regressions": study2()}
    summary["study2_robustness"] = study2_robustness()
    if (RES / "mutation" / "mutation_summary_claude40.json").is_file():
        summary["study2_claude_all_sampled"] = study2("mutation_summary_claude40")
        summary["study2_claude_all_sampled_robustness"] = study2_robustness("mutation_summary_claude40")
    out_path = RES / "validity_summary.json"
    out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    s1 = summary["study1_fix_commit_replay"]
    audit = s1["new_test_audit"]
    print(f"Study 1: {audit['new_in_fix_commit']}/{audit['failing_tests']} failing tests were added by the fix commit")
    print(f"  lexical mean APFD={s1['lexical_mean_apfd']:.4f}, median rank={s1['lexical_median_rank']}; claude={s1.get('claude')}")
    _show(s1["wilcoxon_tests"])
    print(f"  additional mean APFD={s1['additional_mean_apfd']:.4f}, median rank={s1['additional_median_rank']}")
    _show(s1["baseline_tests"], only="")
    print(f"  random candidate order: {s1['random_candidates']}")
    for key, rob_key in (("study2_seeded_regressions", "study2_robustness"),
                         ("study2_claude_all_sampled", "study2_claude_all_sampled_robustness")):
        if key not in summary:
            continue
        s2, rob = summary[key], summary[rob_key]
        print(f"\n{key}: n={s2['num_cases']}, {s2['apfd_comparisons']} APFD comparisons, "
              f"order-dependent cases {s2['order_dependent_cases']}")
        for name, st in s2["per_strategy"].items():
            print(f"  {name:<11} mean_apfd={st['mean_apfd']:.4f} med_rank={st['median_rank']:<6} mean_rank={st['mean_rank']:<8} "
                  f"rank1={st['rank1_cases']:<3} top5={st['top5_cases']:<3} fb={st['fallbacks']}/{st['llm_calls']}")
        _show(s2["wilcoxon_tests"])
        print(" additional-coverage baseline (own Holm family):")
        _show(s2["baseline_tests"], only="")
        print(" metric x unit, fixed failing list (unadjusted):")
        for t in rob["verdict_grid_unadjusted"]:
            print(f"  {t['comparison']:<38} per {t['unit']:<9} W/T/L={t['wins']}/{t['ties']}/{t['losses']} p={t['p_value']:.4f}")
        print(" fixed failing set:")
        _show(rob["fixed_failing_set"]["wilcoxon_tests"])
        print(" extra (unadjusted): random-order expectation and hunk-aware name control")
        _show(rob["fixed_failing_set"]["extra_tests_unadjusted"])
        fc = rob["function_clusters"]
        print(f" clustered by function: {fc['num_functions']} functions, repeated: {fc['largest_clusters']}")
        _show(fc["wilcoxon_tests"])
        print(f" lexical effect: {rob['lexical_effect']}")
        print(f" movable breakdown: {rob['movable_breakdown']}")
    print(f"Saved {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
