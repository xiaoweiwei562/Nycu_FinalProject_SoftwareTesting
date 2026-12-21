"""Study 2: seeded regressions (mutants) that only pre-existing tests can catch.

Stages (run in this order):
  discover  sample mutants of tomlkit/*.py, keep the ones killed by a small set of old tests
  prepare   build one coverage map, then store diff + rule + lexical order per mutant
  llm       call one LLM model per mutant (repeatable for several models, resumable)
  execute   run every ordering with pytest and write the summary JSON / CSV
  baseline  run the additional-coverage baseline and add it to the summaries written by execute
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
from pathlib import Path
import random
import shutil
import subprocess
import threading
import time

from rtp_tool.additional_prioritizer import prioritize_by_additional
from rtp_tool.coverage_mapper import build_coverage_map
from rtp_tool.diff_parser import get_git_diff, parse_unified_diff
from rtp_tool.hybrid_prioritizer import prioritize_by_rrf
from rtp_tool.lexical_prioritizer import prioritize_by_lexical
from rtp_tool.llm_prioritizer import LLMConfig, prioritize_by_llm
from rtp_tool.metrics import aggregate_runs, compute_metrics
from rtp_tool.mutation import Mutant, apply_mutant, generate_mutants
from rtp_tool.pytest_runner import collect_tests, run_ordered_tests
from rtp_tool.rule_prioritizer import PrioritizationResult, prioritize_by_rule

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPO = ROOT / "benchmarks" / "repos" / "tomlkit"
CASES_PATH = ROOT / "benchmarks" / "mutation_cases.json"
OUT_DIR = ROOT / "benchmarks" / "results" / "mutation"
PYTEST_ARGS = ["--ignore=tests/test_toml_tests.py"]
SOURCE_DIR = "tomlkit"
MAX_FAIL_FRACTION = 0.10


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True, encoding="utf-8", errors="replace", check=True
    )
    return proc.stdout.strip()


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8", newline="") as f:
        return f.read()


def _write(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write(text)


def _clear_pycache(repo: Path) -> None:
    for cache in (repo / SOURCE_DIR).rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)


def _require_clean(repo: Path) -> None:
    """Refuse to touch local changes, and undo what TOMLKit's own tests leave behind.

    On Windows one of them rewrites its test data with other line endings, which
    changes the coverage of the next run a little (see ``live_demo.py``).
    """
    if _git(repo, "status", "--porcelain", "--", SOURCE_DIR):
        raise RuntimeError(f"{repo / SOURCE_DIR} has local changes; restore it before running")
    _git(repo, "checkout", "--quiet", "--", "tests/examples/example.toml")


class _Applied:
    """Context manager that applies one mutant and always restores the file."""

    def __init__(self, repo: Path, mutant: Mutant):
        self.path = repo / mutant.rel_file
        self.mutant = mutant
        self.original = ""

    def __enter__(self) -> "_Applied":
        self.original = _read(self.path)
        _write(self.path, apply_mutant(self.original, self.mutant))
        return self

    def __exit__(self, *exc) -> None:
        _write(self.path, self.original)


def _mutant_from(case: dict) -> Mutant:
    return Mutant(
        rel_file=case["rel_file"],
        lineno=case["lineno"],
        col=case["col"],
        end_col=case["end_col"],
        operator=case["operator"],
        original=case["original"],
        replacement=case["replacement"],
    )


def _describe_change(repo: Path, mutant: Mutant) -> dict:
    source = _read(repo / mutant.rel_file)
    return {
        **mutant.to_dict(),
        "line": source.split("\n")[mutant.lineno - 1].strip(),
        "mutated_line": apply_mutant(source, mutant).split("\n")[mutant.lineno - 1].strip(),
    }


def cmd_discover(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    _require_clean(repo)
    _clear_pycache(repo)
    base_commit = _git(repo, "rev-parse", "HEAD")
    all_tests = collect_tests(repo, pytest_args=PYTEST_ARGS)
    baseline = run_ordered_tests(repo, all_tests, pytest_args=PYTEST_ARGS)
    if baseline.failed_records or len(baseline.records) != len(all_tests):
        raise RuntimeError("baseline suite is not green; cannot seed regressions")
    total = len(all_tests)
    print(f"baseline green: {total} tests at {base_commit[:7]}", flush=True)

    rng = random.Random(args.seed)
    per_file: dict[str, list[Mutant]] = {}
    for path in sorted((repo / SOURCE_DIR).glob("*.py")):
        rel = f"{SOURCE_DIR}/{path.name}"
        mutants = generate_mutants(_read(path), rel)
        rng.shuffle(mutants)
        if mutants:
            per_file[rel] = mutants
    generated = sum(len(v) for v in per_file.values())
    print(f"generated {generated} mutants in {len(per_file)} files", flush=True)

    # Round-robin over files so one large file does not dominate the sample.
    queue: list[Mutant] = []
    while any(per_file.values()):
        for rel in sorted(per_file):
            if per_file[rel]:
                queue.append(per_file[rel].pop())

    counts = {"survived": 0, "crash_or_timeout": 0, "too_broad": 0, "accepted": 0}
    cases: list[dict] = []
    uncaught: list[dict] = []
    evaluated = 0
    for mutant in queue:
        if len(cases) >= args.target or evaluated >= args.max_eval:
            break
        evaluated += 1
        try:
            with _Applied(repo, mutant):
                result = run_ordered_tests(repo, all_tests, pytest_args=PYTEST_ARGS, timeout_sec=args.timeout)
        except subprocess.TimeoutExpired:
            counts["crash_or_timeout"] += 1
            continue
        failed = result.failed_records
        if len(result.records) != total:
            counts["crash_or_timeout"] += 1
        elif not failed:
            counts["survived"] += 1
            uncaught.append(_describe_change(repo, mutant))
        elif len(failed) > MAX_FAIL_FRACTION * total:
            counts["too_broad"] += 1
        else:
            counts["accepted"] += 1
            case = mutant.to_dict()
            case["case_id"] = f"mut_{len(cases) + 1:02d}"
            case["total_tests"] = total
            case["total_failures"] = len(failed)
            case["original_first_fail_rank"] = failed[0].rank
            case["failing_tests"] = [r.nodeid for r in failed]
            cases.append(case)
            print(
                f"  {case['case_id']} {mutant.mutant_id} '{mutant.original.strip()}' -> "
                f"'{mutant.replacement.strip()}': {len(failed)} failing, first at {failed[0].rank}",
                flush=True,
            )

    payload = {
        "base_commit": base_commit,
        "seed": args.seed,
        "pytest_args": PYTEST_ARGS,
        "generated_mutants": generated,
        "evaluated_mutants": evaluated,
        "selection_rule": (
            "seeded shuffle per file, round-robin across files, keep mutants where the full suite still "
            f"collects and 1 <= failing tests <= {int(MAX_FAIL_FRACTION * 100)}% of the suite"
        ),
        "counts": counts,
        "cases": cases,
    }
    CASES_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    # Changes that no TOMLKit test notices: not usable as cases, but they show gaps in its suite.
    (OUT_DIR / "uncaught_mutants.json").write_text(json.dumps(uncaught, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"evaluated {evaluated}: {counts}; saved {CASES_PATH}", flush=True)
    return 0


def _load_cases(limit: int | None = None) -> dict:
    """Load the sampled mutants; ``limit`` keeps the first N in sampling order."""
    data = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    data["sampled_cases"] = len(data["cases"])
    if limit:
        data["cases"] = data["cases"][:limit]
    return data


def _bundle_path(case_id: str) -> Path:
    return OUT_DIR / "bundles" / f"{case_id}.json"


def cmd_prepare(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    _require_clean(repo)
    _clear_pycache(repo)
    data = _load_cases()
    (OUT_DIR / "bundles").mkdir(parents=True, exist_ok=True)

    cov_map = build_coverage_map(repo, source_dir=SOURCE_DIR, pytest_args=PYTEST_ARGS)
    all_tests = collect_tests(repo, pytest_args=PYTEST_ARGS)
    print(f"coverage built in {cov_map.build_time_sec:.2f}s ({cov_map.mapped_tests}/{cov_map.total_tests})", flush=True)
    (OUT_DIR / "all_tests.json").write_text(json.dumps(all_tests), encoding="utf-8")

    for case in data["cases"]:
        mutant = _mutant_from(case)
        with _Applied(repo, mutant):
            t0 = time.perf_counter()
            raw_diff = get_git_diff(repo, pathspecs=[f"{SOURCE_DIR}/"])
            diff = parse_unified_diff(raw_diff)
            diff_sec = time.perf_counter() - t0
        rule = prioritize_by_rule(diff, cov_map, all_tests)
        lexical = prioritize_by_lexical(diff, rule, all_tests)
        failing = set(case["failing_tests"])
        bundle = {
            "case_id": case["case_id"],
            "raw_diff": raw_diff,
            "diff_sec": round(diff_sec, 6),
            "coverage_build_time_sec": cov_map.build_time_sec,
            "rule_candidates": rule.candidates,
            "rule_scores": rule.scores,
            "rule_latency_sec": rule.latency_sec,
            "rule_fallback_reason": rule.fallback_reason,
            "lexical_candidates": lexical.candidates,
            "lexical_latency_sec": lexical.latency_sec,
            "missed_failures": len(failing - set(rule.candidates)),
        }
        _bundle_path(case["case_id"]).write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
        print(
            f"  {case['case_id']}: candidates={len(rule.candidates)}, failing={len(failing)}, "
            f"missed={bundle['missed_failures']}",
            flush=True,
        )
    return 0


def _rule_result(bundle: dict, all_tests: list[str]) -> PrioritizationResult:
    cands = list(bundle["rule_candidates"])
    cand_set = set(cands)
    return PrioritizationResult(
        strategy="rule",
        ordered_tests=cands + [t for t in all_tests if t not in cand_set],
        candidates=cands,
        scores=dict(bundle["rule_scores"]),
        latency_sec=bundle["rule_latency_sec"],
        fallback_used=not cands,
        fallback_reason=bundle["rule_fallback_reason"],
    )


def _is_quota_event(reason: str) -> bool:
    """HTTP 429 from an API, or any CLI-level error, is about the account, not the model's answer."""
    return reason.startswith("http_error: 429") or reason.startswith("claude_cli_error")


def cmd_llm(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    data = _load_cases(args.limit)
    all_tests = json.loads((OUT_DIR / "all_tests.json").read_text(encoding="utf-8"))
    tag_dir = OUT_DIR / args.tag
    tag_dir.mkdir(parents=True, exist_ok=True)
    out_path = tag_dir / "orders.json"
    done: dict = json.loads(out_path.read_text(encoding="utf-8")) if out_path.is_file() else {}
    lock = threading.Lock()
    give_up = threading.Event()

    def run_case(case: dict) -> None:
        if give_up.is_set():
            return
        cid = case["case_id"]
        bundle = json.loads(_bundle_path(cid).read_text(encoding="utf-8"))
        diff = parse_unified_diff(bundle["raw_diff"])
        rule = _rule_result(bundle, all_tests)
        runs = list(done.get(cid, []))
        while len(runs) < args.runs:
            cfg = LLMConfig(
                provider=args.provider, model=args.model, timeout_sec=args.timeout,
                include_test_source=args.with_test_source, audit_dir=tag_dir / "llm_audit" / cid,
            )
            quota_waits = 0
            while True:
                res = prioritize_by_llm(diff=diff, rule_result=rule, all_tests=all_tests, config=cfg, repo_path=repo)
                # Quota events are waited out and never stored as a model fallback.
                if res.fallback_used and _is_quota_event(res.fallback_reason):
                    quota_waits += 1
                    if quota_waits > args.max_quota_waits or give_up.is_set():
                        give_up.set()  # stop the other workers too instead of letting each wait out its own loop
                        raise SystemExit(f"quota still exhausted after {args.max_quota_waits} waits; rerun to resume")
                    print(f"  [{args.tag}] {cid}: {res.fallback_reason[:60]}, waiting {args.quota_wait_sec:.0f}s", flush=True)
                    time.sleep(args.quota_wait_sec)
                    continue
                break
            runs.append(
                {
                    "candidate_order": res.ordered_tests[: len(rule.candidates)],
                    "fallback_used": res.fallback_used,
                    "fallback_reason": res.fallback_reason,
                    "llm_latency_sec": res.latency_sec,
                    "prompt_tokens": res.prompt_tokens,
                    "completion_tokens": res.completion_tokens,
                    "cost_usd": res.estimated_cost_usd,
                    "rate_limit_retries": quota_waits,
                }
            )
            with lock:
                done[cid] = runs
                out_path.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
            print(
                f"  [{args.tag}] {cid} run {len(runs)}/{args.runs}: fallback={res.fallback_used} "
                f"{res.fallback_reason[:60]} latency={res.latency_sec:.2f}s",
                flush=True,
            )
            if args.delay_sec > 0:
                time.sleep(args.delay_sec)

    pending = [c for c in data["cases"] if len(done.get(c["case_id"], [])) < args.runs]
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for future in [pool.submit(run_case, case) for case in pending]:
            future.result()
    return 0


def _write_csv(payload: dict, path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            ["case_id", "mutant_id", "operator", "change", "total_failures", "candidate_count", "strategy",
             "first_fail_rank_median", "apfd_median", "top5_ratio_median", "ttff_sec_median", "fallbacks"]
        )
        for entry in payload["cases"]:
            for strat in payload["strategies"]:
                s_data = entry["strategies"][strat]
                summ = s_data["summary"]
                writer.writerow(
                    [entry["case_id"], entry["mutant_id"], entry["operator"],
                     f"{entry['original']} -> {entry['replacement']}", entry["total_failures"],
                     entry["candidate_count"], strat, summ["first_fail_rank"]["median"], summ["apfd"]["median"],
                     summ["top5_fault_ratio"]["median"], summ["time_to_first_failure_sec"]["median"],
                     sum(1 for m in s_data["meta"] if m.get("fallback_used"))]
                )


def cmd_execute(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    _require_clean(repo)
    _clear_pycache(repo)
    data = _load_cases(args.limit)
    all_tests = json.loads((OUT_DIR / "all_tests.json").read_text(encoding="utf-8"))
    llm_orders = {
        tag: json.loads((OUT_DIR / tag / "orders.json").read_text(encoding="utf-8")) for tag in args.llm_tags
    }
    strategies = ["original", "rule", "lexical"]
    for tag in args.llm_tags:
        strategies += [f"llm_{tag}", f"rrf_{tag}"]

    results: list[dict] = []
    for case in data["cases"]:
        cid = case["case_id"]
        bundle = json.loads(_bundle_path(cid).read_text(encoding="utf-8"))
        rule = _rule_result(bundle, all_tests)
        cand_set = set(rule.candidates)
        remainder = [t for t in all_tests if t not in cand_set]
        base_overhead = bundle["diff_sec"] + bundle["rule_latency_sec"]
        expected_failing = set(case["failing_tests"])
        cache: dict[str, object] = {}

        def run(order: list[str], overhead: float):
            key = hashlib.sha1("\n".join(order).encode("utf-8")).hexdigest()
            if key not in cache:
                cache[key] = run_ordered_tests(repo, order, pytest_args=PYTEST_ARGS)
            execution = cache[key]
            execution.extra_overhead_sec = round(overhead, 6)
            return compute_metrics(execution, rule.candidates)

        entry = {
            "case_id": cid,
            "mutant_id": case["mutant_id"],
            "operator": case["operator"],
            "original": case["original"].strip(),
            "replacement": case["replacement"].strip(),
            "total_tests": len(all_tests),
            "total_failures": case["total_failures"],
            "candidate_count": len(rule.candidates),
            "missed_failures": bundle["missed_failures"],
            "strategies": {},
        }
        with _Applied(repo, _mutant_from(case)):
            plan: dict[str, list[tuple[list[str], float, dict]]] = {
                "original": [(all_tests, bundle["diff_sec"], {})],
                "rule": [(rule.ordered_tests, base_overhead, {})],
                "lexical": [
                    (bundle["lexical_candidates"] + remainder, base_overhead + bundle["lexical_latency_sec"], {})
                ],
            }
            for tag in args.llm_tags:
                plan[f"llm_{tag}"], plan[f"rrf_{tag}"] = [], []
                for run_meta in llm_orders[tag][cid][: args.runs]:
                    llm_order = run_meta["candidate_order"] + remainder
                    meta = {k: v for k, v in run_meta.items() if k != "candidate_order"}
                    overhead = base_overhead + run_meta["llm_latency_sec"]
                    plan[f"llm_{tag}"].append((llm_order, overhead, meta))
                    llm_res = PrioritizationResult(
                        strategy="llm",
                        ordered_tests=llm_order,
                        candidates=list(rule.candidates),
                        fallback_used=run_meta["fallback_used"],
                        fallback_reason=run_meta["fallback_reason"],
                    )
                    fused = prioritize_by_rrf(rule, llm_res, all_tests, k=60)
                    plan[f"rrf_{tag}"].append((fused.ordered_tests, overhead + fused.latency_sec, meta))

            for strat in strategies:
                metrics = [run(order, overhead) for order, overhead, _ in plan[strat]]
                entry["strategies"][strat] = {
                    "summary": aggregate_runs(metrics).to_dict(),
                    "runs": [m.to_dict() for m in metrics],
                    "meta": [meta for _, _, meta in plan[strat]],
                }
            # Compare every executed order, not only the original one: order-dependent tests show up here.
            entry["failing_set_stable"] = all(
                {r.nodeid for r in execution.failed_records} == expected_failing for execution in cache.values()
            )

        results.append(entry)
        ranks = {s: entry["strategies"][s]["summary"]["first_fail_rank"]["median"] for s in strategies}
        print(f"  {cid}: cand={entry['candidate_count']} ranks={ranks}", flush=True)

    payload = {
        "base_commit": data["base_commit"],
        "seed": data["seed"],
        "sampled_cases": data["sampled_cases"],
        "strategies": strategies,
        "num_cases": len(results),
        "cases": results,
    }
    (OUT_DIR / f"{args.out_name}.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    _write_csv(payload, OUT_DIR / f"{args.out_name}.csv")
    print(f"saved {OUT_DIR / (args.out_name + '.json')}", flush=True)
    return 0


def cmd_baseline(args: argparse.Namespace) -> int:
    """Add the "additional" strategy to finished summaries without touching the other results.

    It needs no LLM call. The run happens in another session than ``execute``, so
    its times are not comparable with the other rows; ranks and APFD are.
    """
    repo = Path(args.repo).resolve()
    _require_clean(repo)
    _clear_pycache(repo)
    data = _load_cases()
    all_tests = json.loads((OUT_DIR / "all_tests.json").read_text(encoding="utf-8"))
    cov_map = build_coverage_map(repo, source_dir=SOURCE_DIR, pytest_args=PYTEST_ARGS)
    results: dict[str, dict] = {}
    for case in data["cases"]:
        cid = case["case_id"]
        bundle = json.loads(_bundle_path(cid).read_text(encoding="utf-8"))
        rule = _rule_result(bundle, all_tests)
        ranked = prioritize_by_additional(rule, cov_map, all_tests)
        bundle["additional_candidates"] = ranked.candidates
        _bundle_path(cid).write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
        with _Applied(repo, _mutant_from(case)):
            execution = run_ordered_tests(
                repo, ranked.ordered_tests, pytest_args=PYTEST_ARGS,
                extra_overhead_sec=bundle["diff_sec"] + bundle["rule_latency_sec"] + ranked.latency_sec,
            )
        metrics = compute_metrics(execution, rule.candidates)
        results[cid] = {"summary": aggregate_runs([metrics]).to_dict(), "runs": [metrics.to_dict()], "meta": [{}]}
        print(f"  {cid}: rank={metrics.first_fail_rank} apfd={metrics.apfd}", flush=True)
    for name in args.summaries:
        path = OUT_DIR / f"{name}.json"
        summary = json.loads(path.read_text(encoding="utf-8"))
        if "additional" not in summary["strategies"]:
            summary["strategies"].insert(summary["strategies"].index("rule") + 1, "additional")
        for entry in summary["cases"]:
            entry["strategies"]["additional"] = results[entry["case_id"]]
        path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        _write_csv(summary, OUT_DIR / f"{name}.csv")
        print(f"updated {path}", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=str(DEFAULT_REPO))
    sub = parser.add_subparsers(dest="stage", required=True)

    p = sub.add_parser("discover")
    p.add_argument("--seed", type=int, default=29)
    p.add_argument("--target", type=int, default=40)
    p.add_argument("--max-eval", type=int, default=400)
    p.add_argument("--timeout", type=int, default=60)
    p.set_defaults(func=cmd_discover)

    p = sub.add_parser("prepare")
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("llm")
    p.add_argument("--tag", required=True, help="Short label for this model, e.g. 120b")
    p.add_argument("--provider", default="groq", choices=["gemini", "deepseek", "groq", "openai", "claude_cli"])
    p.add_argument("--model", default=None)
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--timeout", type=float, default=45.0)
    p.add_argument("--delay-sec", type=float, default=0.0)
    p.add_argument("--limit", type=int, default=None, help="Only the first N sampled mutants")
    p.add_argument("--quota-wait-sec", type=float, default=300.0)
    p.add_argument("--max-quota-waits", type=int, default=60)
    p.add_argument("--workers", type=int, default=1, help="Cases to run in parallel (keep 1 for rate-limited APIs)")
    p.add_argument(
        "--with-test-source", action="store_true",
        help="Also show the LLM the test code (off in all reported results: they use test names only)",
    )
    p.set_defaults(func=cmd_llm)

    p = sub.add_parser("execute")
    p.add_argument("--llm-tags", nargs="*", default=[])
    p.add_argument("--limit", type=int, default=None, help="Only the first N sampled mutants")
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--out-name", default="mutation_summary", help="Base name of the summary JSON / CSV")
    p.set_defaults(func=cmd_execute)

    p = sub.add_parser("baseline")
    p.add_argument("--summaries", nargs="+", default=["mutation_summary", "mutation_summary_claude40"])
    p.set_defaults(func=cmd_baseline)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
