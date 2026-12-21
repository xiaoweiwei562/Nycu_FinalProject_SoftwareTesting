"""Run regression test prioritization benchmark across verified TOMLKit cases."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import subprocess
import time

from rtp_tool.additional_prioritizer import prioritize_by_additional
from rtp_tool.coverage_mapper import build_coverage_map
from rtp_tool.diff_parser import get_git_diff, parse_unified_diff
from rtp_tool.lexical_prioritizer import prioritize_by_lexical
from rtp_tool.llm_prioritizer import LLMConfig, prioritize_by_llm
from rtp_tool.metrics import aggregate_runs, compute_metrics
from rtp_tool.pytest_runner import collect_tests, run_ordered_tests
from rtp_tool.rule_prioritizer import prioritize_by_rule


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


def run_benchmark(
    repo: Path,
    cases_path: Path,
    out_dir: Path,
    strategies: list[str],
    num_runs: int = 3,
    provider: str = "gemini",
    model: str | None = None,
    timeout_sec: float = 45.0,
    delay_sec: float = 0.0,
    with_test_source: bool = False,
) -> dict:
    repo = repo.resolve()
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    audit_dir = out_dir / "llm_audit"
    orig_ref = _git(repo, "rev-parse", "HEAD").stdout.strip()

    all_case_results: list[dict] = []

    try:
        for case in cases:
            cid = case["case_id"]
            sha = case["commit"]
            parent = case["parent_commit"]
            p_args = list(case.get("pytest_args", []))
            print(f"\n=== Case {cid}: {case['subject'][:72]} ===", flush=True)

            # Checkout fixed commit C and build coverage map on baseline.
            _git(repo, "checkout", "-f", sha)
            _git(repo, "clean", "-fd")
            cov_map = build_coverage_map(repo, source_dir="tomlkit", pytest_args=p_args)
            print(
                f"  coverage built in {cov_map.build_time_sec:.2f}s "
                f"({cov_map.mapped_tests}/{cov_map.total_tests} tests mapped)",
                flush=True,
            )

            # Revert only tomlkit/ to parent commit (keep tests/ at C).
            _git(repo, "checkout", parent, "--", "tomlkit/")
            _git(repo, "reset", "HEAD", "--", "tomlkit/")
            t_diff = time.perf_counter()
            raw_diff = get_git_diff(repo, pathspecs=["tomlkit/"])
            diff = parse_unified_diff(raw_diff)
            diff_sec = time.perf_counter() - t_diff
            all_tests = collect_tests(repo, pytest_args=p_args)

            # Pre-compute rule prioritization once (deterministic) for candidate set.
            rule_res = prioritize_by_rule(diff, cov_map, all_tests)

            case_entry: dict = {
                "case_id": cid,
                "commit": sha,
                "short_commit": case["short_commit"],
                "date": case["date"],
                "subject": case["subject"],
                "changed_code_lines": diff.total_changed_code_lines,
                "total_tests": len(all_tests),
                "total_failures": case["total_failures"],
                "candidate_count": len(rule_res.candidates),
                "coverage_build_time_sec": cov_map.build_time_sec,
                "strategies": {},
            }

            for strat in strategies:
                runs_metrics = []
                meta_list = []

                for r_idx in range(1, num_runs + 1):
                    if strat == "original":
                        order = all_tests
                        candidates = []
                        overhead = diff_sec
                        meta = {"fallback_used": False, "fallback_reason": "", "cost_usd": 0.0, "llm_latency_sec": 0.0}
                    elif strat == "rule":
                        r_res = prioritize_by_rule(diff, cov_map, all_tests)
                        order = r_res.ordered_tests
                        candidates = r_res.candidates
                        overhead = diff_sec + r_res.latency_sec
                        meta = {
                            "fallback_used": r_res.fallback_used,
                            "fallback_reason": r_res.fallback_reason,
                            "cost_usd": 0.0,
                            "llm_latency_sec": 0.0,
                        }
                    elif strat in ("lexical", "additional"):
                        x_res = (
                            prioritize_by_lexical(diff, rule_res, all_tests)
                            if strat == "lexical"
                            else prioritize_by_additional(rule_res, cov_map, all_tests)
                        )
                        order = x_res.ordered_tests
                        candidates = x_res.candidates
                        overhead = diff_sec + rule_res.latency_sec + x_res.latency_sec
                        meta = {
                            "fallback_used": x_res.fallback_used,
                            "fallback_reason": x_res.fallback_reason,
                            "cost_usd": 0.0,
                            "llm_latency_sec": 0.0,
                        }
                    elif strat == "llm":
                        if delay_sec > 0:
                            time.sleep(delay_sec)
                        cfg = LLMConfig(
                            provider=provider,
                            model=model,
                            timeout_sec=timeout_sec,
                            include_test_source=with_test_source,
                            audit_dir=audit_dir / cid,
                        )
                        l_res = prioritize_by_llm(
                            diff=diff,
                            rule_result=rule_res,
                            all_tests=all_tests,
                            config=cfg,
                            repo_path=repo,
                        )
                        order = l_res.ordered_tests
                        candidates = l_res.candidates
                        overhead = diff_sec + rule_res.latency_sec + l_res.latency_sec
                        meta = {
                            "fallback_used": l_res.fallback_used,
                            "fallback_reason": l_res.fallback_reason,
                            "cost_usd": l_res.estimated_cost_usd,
                            "prompt_tokens": l_res.prompt_tokens,
                            "completion_tokens": l_res.completion_tokens,
                            "llm_latency_sec": l_res.latency_sec,
                            "audit_log_path": l_res.audit_log_path,
                        }
                    else:
                        raise ValueError(f"Unknown strategy: {strat}")

                    exec_res = run_ordered_tests(
                        repo_path=repo,
                        ordered_nodeids=order,
                        extra_overhead_sec=overhead,
                        pytest_args=p_args,
                    )
                    m = compute_metrics(exec_res, candidates)
                    runs_metrics.append(m)
                    meta_list.append(meta)
                    print(
                        f"  [{strat}] run {r_idx}/{num_runs}: "
                        f"rank={m.first_fail_rank}, ttff={m.time_to_first_failure_sec:.3f}s, "
                        f"top5={m.top5_fault_ratio:.2f}, apfd={m.apfd:.4f}, "
                        f"missed={m.missed_failures_in_candidates}",
                        flush=True,
                    )

                agg = aggregate_runs(runs_metrics)
                case_entry["strategies"][strat] = {
                    "summary": agg.to_dict(),
                    "runs": [m.to_dict() for m in runs_metrics],
                    "meta": meta_list,
                }

            all_case_results.append(case_entry)
    finally:
        _git(repo, "checkout", "-f", orig_ref, check=False)
        _git(repo, "clean", "-fd", check=False)

    tag = "_".join(strategies)
    summary_json = out_dir / f"{tag}_summary.json"
    summary_csv = out_dir / f"{tag}_summary.csv"

    payload = {
        "strategies": strategies,
        "num_runs_per_case": num_runs,
        "num_cases": len(all_case_results),
        "provider": provider if "llm" in strategies else None,
        "model": model if "llm" in strategies else None,
        "cases": all_case_results,
    }
    summary_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    with summary_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "case_id",
                "short_commit",
                "subject",
                "changed_code_lines",
                "total_tests",
                "total_failures",
                "candidate_count",
                "coverage_build_time_sec",
                "strategy",
                "first_fail_rank_median",
                "first_fail_rank_min",
                "first_fail_rank_max",
                "ttff_sec_median",
                "ttff_sec_min",
                "ttff_sec_max",
                "top5_ratio_median",
                "apfd_median",
                "missed_failures_median",
                "total_cost_usd",
                "any_fallback",
            ]
        )
        for entry in all_case_results:
            for strat in strategies:
                s_data = entry["strategies"][strat]
                summ = s_data["summary"]
                total_cost = round(sum(m.get("cost_usd", 0.0) for m in s_data["meta"]), 8)
                any_fb = any(m.get("fallback_used", False) for m in s_data["meta"])
                writer.writerow(
                    [
                        entry["case_id"],
                        entry["short_commit"],
                        entry["subject"],
                        entry["changed_code_lines"],
                        entry["total_tests"],
                        entry["total_failures"],
                        entry["candidate_count"],
                        entry["coverage_build_time_sec"],
                        strat,
                        summ["first_fail_rank"]["median"],
                        summ["first_fail_rank"]["min"],
                        summ["first_fail_rank"]["max"],
                        summ["time_to_first_failure_sec"]["median"],
                        summ["time_to_first_failure_sec"]["min"],
                        summ["time_to_first_failure_sec"]["max"],
                        summ["top5_fault_ratio"]["median"],
                        summ["apfd"]["median"],
                        summ["missed_failures_in_candidates"]["median"],
                        total_cost,
                        any_fb,
                    ]
                )

    print(f"\nSaved benchmark summary to {summary_json} and {summary_csv}")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default="benchmarks/repos/tomlkit")
    parser.add_argument("--cases", default="benchmarks/tomlkit_cases.json")
    parser.add_argument("--out-dir", default="benchmarks/results")
    parser.add_argument("--strategies", nargs="+", default=["original", "rule"], choices=["original", "rule", "additional", "lexical", "llm"])
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--provider", default="gemini", choices=["gemini", "deepseek", "groq", "openai", "claude_cli"])
    parser.add_argument("--model", default=None)
    parser.add_argument("--timeout", type=float, default=45.0)
    parser.add_argument("--delay-sec", type=float, default=0.0)
    parser.add_argument(
        "--with-test-source", action="store_true",
        help="Also show the LLM the test code (off in all reported results: they use test names only)",
    )
    args = parser.parse_args()

    run_benchmark(
        repo=Path(args.repo),
        cases_path=Path(args.cases),
        out_dir=Path(args.out_dir),
        strategies=args.strategies,
        num_runs=args.runs,
        provider=args.provider,
        model=args.model,
        timeout_sec=args.timeout,
        delay_sec=args.delay_sec,
        with_test_source=args.with_test_source,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
