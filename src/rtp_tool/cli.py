"""Command-line interface for rtp-tool."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import shlex
import sys
import time

from .additional_prioritizer import prioritize_by_additional
from .coverage_mapper import CoverageMap, build_coverage_map, current_commit
from .diff_parser import get_git_diff, parse_unified_diff
from .function_fallback import read_base_file, widen_to_functions
from .hybrid_prioritizer import prioritize_by_rrf
from .lexical_prioritizer import prioritize_by_lexical
from .llm_prioritizer import LLMConfig, prioritize_by_llm
from .metrics import aggregate_runs, compute_metrics
from .pytest_runner import collect_tests, run_ordered_tests
from .rule_prioritizer import PrioritizationResult, prioritize_by_rule


def _emit(payload: dict, output: str | None) -> None:
    """Write the result as JSON to a file, or print it."""
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if output:
        out = Path(output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        return
    try:
        text.encode(sys.stdout.encoding or "utf-8")
    except UnicodeEncodeError:
        # A redirected Windows console uses its code page; plain ASCII JSON holds the same data.
        text = json.dumps(payload, indent=2)
    print(text)


def _split_pytest_args(text: str) -> list[str] | None:
    """Split ``--pytest-args`` like a shell would, keeping backslashes of Windows paths."""
    if not text:
        return None
    return shlex.split(text.replace("\\", "\\\\") if os.name == "nt" else text)


def _join_pytest_args(argv: list[str]) -> list[str]:
    """argparse rejects a separate value that starts with "-", so glue it to ``--pytest-args``."""
    joined: list[str] = []
    for arg in argv:
        if joined and joined[-1] == "--pytest-args":
            joined[-1] = f"--pytest-args={arg}"
        else:
            joined.append(arg)
    return joined


def _load_coverage(args: argparse.Namespace, repo: Path) -> CoverageMap | None:
    if not args.coverage_map:
        return None
    cov_path = Path(args.coverage_map)
    if not cov_path.is_file():
        raise FileNotFoundError(f"coverage map not found: {cov_path} (create it with 'rtp-tool build-coverage')")
    cov_map = CoverageMap.load(cov_path)
    base_ref = args.base_ref or "HEAD"
    if cov_map.base_commit and cov_map.base_commit != current_commit(repo, base_ref):
        print(
            f"WARNING: the coverage map was built at {cov_map.base_commit[:7]}, but the change is compared with "
            f"{base_ref}; line numbers may not match, rebuild it with 'rtp-tool build-coverage'",
            file=sys.stderr,
        )
    return cov_map


def _cmd_build_coverage(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    out = Path(args.output).resolve()
    pytest_args = _split_pytest_args(args.pytest_args)
    cov_map = build_coverage_map(
        repo_path=repo,
        output_path=out,
        source_dir=args.source_dir,
        pytest_args=pytest_args,
    )
    print(
        json.dumps(
            {
                "output": str(out),
                "build_time_sec": cov_map.build_time_sec,
                "total_tests": cov_map.total_tests,
                "mapped_tests": cov_map.mapped_tests,
            },
            indent=2,
        )
    )
    return 0


def _prioritize_once(
    args: argparse.Namespace,
    repo: Path,
) -> tuple[PrioritizationResult, float]:
    t0 = time.perf_counter()
    pathspecs = [args.diff_path] if args.diff_path else None
    # Comparing with HEAD also covers changes that are already staged with "git add".
    raw_diff = get_git_diff(repo, base_ref=args.base_ref or "HEAD", pathspecs=pathspecs)
    diff = parse_unified_diff(raw_diff)
    diff_sec = time.perf_counter() - t0

    pytest_args = _split_pytest_args(args.pytest_args)
    cov_map = _load_coverage(args, repo)
    if cov_map is not None:
        diff = widen_to_functions(diff, cov_map, lambda path: read_base_file(repo, args.base_ref or "HEAD", path))
    all_tests = collect_tests(repo, pytest_args=pytest_args)

    if args.strategy == "original":
        return (
            PrioritizationResult(
                strategy="original",
                ordered_tests=all_tests,
                candidates=[],
                latency_sec=round(diff_sec, 6),
            ),
            diff_sec,
        )

    rule_res = prioritize_by_rule(diff, cov_map, all_tests)
    if args.strategy == "rule":
        overhead = diff_sec + rule_res.latency_sec
        return rule_res, overhead

    if args.strategy == "additional":
        add_res = prioritize_by_additional(rule_res, cov_map, all_tests)
        return add_res, diff_sec + rule_res.latency_sec + add_res.latency_sec

    if args.strategy == "lexical":
        lex_res = prioritize_by_lexical(diff, rule_res, all_tests)
        return lex_res, diff_sec + rule_res.latency_sec + lex_res.latency_sec

    if args.strategy in ("llm", "rrf"):
        cfg = LLMConfig(
            provider=args.provider,
            model=args.model,
            base_url=args.base_url,
            timeout_sec=args.timeout,
            audit_dir=Path(args.audit_dir) if args.audit_dir else None,
        )
        llm_res = prioritize_by_llm(
            diff=diff,
            rule_result=rule_res,
            all_tests=all_tests,
            config=cfg,
            repo_path=repo,
        )
        overhead = diff_sec + rule_res.latency_sec + llm_res.latency_sec
        if args.strategy == "rrf":
            rrf_res = prioritize_by_rrf(rule_res, llm_res, all_tests)
            return rrf_res, overhead + rrf_res.latency_sec
        return llm_res, overhead

    raise ValueError(f"Unsupported strategy: {args.strategy}")


def _cmd_prioritize(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    result, overhead = _prioritize_once(args, repo)
    payload = asdict(result)
    payload["total_overhead_sec"] = round(overhead, 6)
    _emit(payload, args.output)
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    pytest_args = _split_pytest_args(args.pytest_args)
    result, overhead = _prioritize_once(args, repo)
    exec_res = run_ordered_tests(
        repo_path=repo,
        ordered_nodeids=result.ordered_tests,
        extra_overhead_sec=overhead,
        stop_on_first_fail=args.stop_on_first_fail,
        pytest_args=pytest_args,
    )
    metrics = compute_metrics(exec_res, result.candidates)
    payload = {
        "strategy": result.strategy,
        "fallback_used": result.fallback_used,
        "fallback_reason": result.fallback_reason,
        "candidate_count": len(result.candidates),
        "prioritization_overhead_sec": round(overhead, 6),
        "prompt_tokens": result.prompt_tokens,
        "completion_tokens": result.completion_tokens,
        "estimated_cost_usd": result.estimated_cost_usd,
        "audit_log_path": result.audit_log_path,
        "metrics": metrics.to_dict(),
        "failed_tests": [
            {"rank": r.rank, "nodeid": r.nodeid, "elapsed_sec": r.elapsed_sec}
            for r in exec_res.failed_records
        ],
    }
    _emit(payload, args.output)
    return 1 if exec_res.failed_records else 0


def _cmd_benchmark(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    pytest_args = _split_pytest_args(args.pytest_args)
    runs = []
    fallback_runs = 0
    for _ in range(args.runs):
        res, overhead = _prioritize_once(args, repo)
        fallback_runs += res.fallback_used
        exec_res = run_ordered_tests(
            repo_path=repo,
            ordered_nodeids=res.ordered_tests,
            extra_overhead_sec=overhead,
            pytest_args=pytest_args,
        )
        runs.append(compute_metrics(exec_res, res.candidates))
    summary = aggregate_runs(runs)
    payload = {
        "strategy": args.strategy,
        "runs": [r.to_dict() for r in runs],
        "summary": summary.to_dict(),
        "fallback_used": fallback_runs > 0,
        "fallback_runs": fallback_runs,
    }
    _emit(payload, args.output)
    return 0


def _add_common_prioritize_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--repo", required=True, help="Path to target git repository")
    parser.add_argument(
        "--strategy",
        choices=["original", "rule", "additional", "lexical", "llm", "rrf"],
        default="rule",
        help="Prioritization strategy",
    )
    parser.add_argument("--coverage-map", default=None, help="Path to JSON coverage map")
    parser.add_argument("--base-ref", default=None, help="Git ref to compare with (default: HEAD, i.e. all uncommitted changes)")
    parser.add_argument("--diff-path", default=None, help="Optional pathspec filter for git diff")
    parser.add_argument("--pytest-args", default="", help="Extra pytest args")
    parser.add_argument("--provider", default="gemini", choices=["gemini", "deepseek", "groq", "openai", "claude_cli"])
    parser.add_argument("--model", default=None, help="LLM model name override")
    parser.add_argument("--base-url", default=None, help="OpenAI-compatible base URL override")
    parser.add_argument("--timeout", type=float, default=30.0, help="LLM request timeout (s)")
    parser.add_argument("--audit-dir", default="logs/llm_audit", help="Directory for LLM audit JSON logs")
    parser.add_argument("--output", default=None, help="Write JSON output to file")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rtp-tool",
        description="LLM Assisted Regression Test Prioritization Tool (Group 29)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_cov = sub.add_parser("build-coverage", help="Build per-test coverage map for a repo")
    p_cov.add_argument("--repo", required=True, help="Path to target git repository")
    p_cov.add_argument("--output", required=True, help="Output JSON path for coverage map")
    p_cov.add_argument("--source-dir", default=None, help="Source subdir to measure (e.g. tomlkit)")
    p_cov.add_argument("--pytest-args", default="", help="Extra pytest args")
    p_cov.set_defaults(func=_cmd_build_coverage)

    p_pri = sub.add_parser("prioritize", help="Compute prioritized test ordering only")
    _add_common_prioritize_args(p_pri)
    p_pri.set_defaults(func=_cmd_prioritize)

    p_run = sub.add_parser("run", help="Prioritize and execute pytest suite (exit code 1 if a test fails, like pytest)")
    _add_common_prioritize_args(p_run)
    p_run.add_argument("--stop-on-first-fail", action="store_true")
    p_run.set_defaults(func=_cmd_run)

    p_bench = sub.add_parser("benchmark", help="Run prioritization + execution N times and aggregate")
    _add_common_prioritize_args(p_bench)
    p_bench.add_argument("--runs", type=int, default=3)
    p_bench.set_defaults(func=_cmd_benchmark)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(_join_pytest_args(sys.argv[1:] if argv is None else argv))
    try:
        return args.func(args)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
