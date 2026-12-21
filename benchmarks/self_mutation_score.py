"""Mutation score of rtp-tool's own unit tests, using rtp_tool.mutation on rtp_tool itself.

The package and tests are copied to a temporary folder first, so the working
tree is never modified. Writes ``benchmarks/results/self_mutation_score.json``
(or ``self_mutation_score_before.json`` with ``--baseline``).

Those two files were measured at commit d767520, before and after the first
round of extra tests; run the script there to reproduce them. Two checks were
added in the final audit:

``--boundary`` only moves limits by one step (``<`` to ``<=`` and so on) in every
module and compares the suite before and after the audit.
``--final`` measures today's code, including the module that talks to the LLM.
"""

from __future__ import annotations

import argparse
import ast
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile

from rtp_tool.mutation import Mutant, apply_mutant, generate_mutants

ROOT = Path(__file__).resolve().parent.parent
SURVIVOR_TESTS = "tests/test_mutation_survivors.py"
TARGETS = {
    "rule_prioritizer.py": ["tests/test_rule_prioritizer_bva.py", "tests/test_properties_hypothesis.py"],
    "lexical_prioritizer.py": ["tests/test_lexical_prioritizer.py"],
    "hybrid_prioritizer.py": ["tests/test_properties_hypothesis.py"],
    "metrics.py": ["tests/test_metrics.py", "tests/test_properties_hypothesis.py"],
    "diff_parser.py": ["tests/test_diff_parser_ep_bva.py", "tests/test_properties_hypothesis.py"],
    "mutation.py": ["tests/test_mutation.py"],
}
LLM_EARLIER_TESTS = [
    "tests/test_llm_prioritizer_faults.py", "tests/test_llm_providers.py", "tests/test_claude_cli_provider.py",
    "tests/test_lexical_prioritizer.py", "-k", "not rate_limit",
]
# The suite as it was before the final audit.
EARLIER_TESTS = [
    "tests/test_cli.py", "tests/test_diff_parser_ep_bva.py", "tests/test_integration_e2e.py", "tests/test_metrics.py",
    "tests/test_mutation.py", "tests/test_mutation_survivors.py", "tests/test_properties_hypothesis.py",
    "tests/test_rule_prioritizer_bva.py", *LLM_EARLIER_TESTS,
]
# All tests that do not start pytest in a sub-process.
FAST_TESTS = [
    "tests/test_additional_prioritizer.py", "tests/test_boundaries.py", "tests/test_claude_cli_provider.py",
    "tests/test_diff_parser_ep_bva.py", "tests/test_function_fallback.py", "tests/test_lexical_prioritizer.py",
    "tests/test_llm_prioritizer_faults.py", "tests/test_llm_providers.py", "tests/test_metrics.py",
    "tests/test_mutation.py", "tests/test_mutation_survivors.py", "tests/test_prompt_and_reply.py",
    "tests/test_properties_hypothesis.py", "tests/test_rule_prioritizer_bva.py", "-k", "not test_cli_finds",
]
FINAL_TARGETS = {
    **{module: [*tests, SURVIVOR_TESTS, "tests/test_boundaries.py"] for module, tests in TARGETS.items()},
    "additional_prioritizer.py": ["tests/test_additional_prioritizer.py"],
    "function_fallback.py": ["tests/test_function_fallback.py"],
    "llm_prioritizer.py": [
        "tests/test_llm_prioritizer_faults.py", "tests/test_llm_providers.py", "tests/test_claude_cli_provider.py",
        "tests/test_lexical_prioritizer.py", "tests/test_boundaries.py", "tests/test_prompt_and_reply.py",
    ],
}
_BOUNDARY_SWAP = {ast.Lt: ("<", "<="), ast.LtE: ("<=", "<"), ast.Gt: (">", ">="), ast.GtE: (">=", ">")}


def _run(workdir: Path, test_files: list[str], timeout: int) -> str:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = str(workdir / "src")
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", *test_files],
            cwd=str(workdir), env=env, capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return "timeout"
    return "passed" if proc.returncode == 0 else "failed"


def _copy_project(work: Path) -> None:
    shutil.copytree(ROOT / "src", work / "src", ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
    shutil.copytree(ROOT / "tests", work / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    (work / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n', encoding="utf-8")


def boundary_mutants(source: str, rel_file: str) -> list[Mutant]:
    """Mutants that include or exclude the limit itself, also inside chained comparisons."""
    lines = source.split("\n")
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Compare):
            continue
        for left, op, right in zip([node.left, *node.comparators], node.ops, node.comparators):
            swap = _BOUNDARY_SWAP.get(type(op))
            if swap is None or left.end_lineno != right.lineno or not lines[right.lineno - 1].isascii():
                continue
            gap = lines[right.lineno - 1][left.end_col_offset : right.col_offset]
            if gap.strip() == swap[0]:
                found.append(
                    Mutant(rel_file, right.lineno, left.end_col_offset, right.col_offset, "BOUNDARY", gap, f" {swap[1]} ")
                )
    return sorted(found, key=lambda m: (m.lineno, m.col))


def _killed(jobs: list[tuple[str, Mutant, list[str]]], timeout: int, workers: int) -> list[bool]:
    """For every (source, mutant, tests) job: does at least one of the tests notice the mutant?"""
    with tempfile.TemporaryDirectory(prefix="rtp_selfmut_") as tmp:
        folders: queue.Queue[Path] = queue.Queue()
        for idx in range(workers):
            _copy_project(Path(tmp) / str(idx))
            folders.put(Path(tmp) / str(idx))

        def check(job: tuple[str, Mutant, list[str]]) -> bool:
            source, mutant, tests = job
            work = folders.get()
            path = work / mutant.rel_file
            original = path.read_bytes()
            try:
                path.write_text(apply_mutant(source, mutant), encoding="utf-8", newline="\n")
                return _run(work, tests, timeout) != "passed"
            finally:
                path.write_bytes(original)
                folders.put(work)

        for tests in {tuple(job[2]) for job in jobs}:
            work = folders.get()
            if _run(work, list(tests), timeout) != "passed":
                raise RuntimeError(f"not green before mutation: {tests}")
            folders.put(work)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(check, jobs))


def _describe(source: str, mutant: Mutant) -> dict:
    return {
        "mutant_id": mutant.mutant_id,
        "line": source.split("\n")[mutant.lineno - 1].strip(),
        "original": mutant.original.strip(),
        "replacement": mutant.replacement.strip(),
    }


def _save(report: dict, name: str) -> None:
    out_path = ROOT / "benchmarks" / "results" / name
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"saved {out_path}")


def run_boundary(timeout: int, workers: int) -> int:
    """Check every boundary mutant of the package with the suite before and after the audit."""
    mutants = []
    for path in sorted((ROOT / "src" / "rtp_tool").glob("*.py")):
        source = path.read_text(encoding="utf-8")
        mutants += [(source, m) for m in boundary_mutants(source, f"src/rtp_tool/{path.name}")]
    after = _killed([(s, m, FAST_TESTS) for s, m in mutants], timeout, workers)
    # What the fast tests miss gets a second look with the complete suite.
    missed = [i for i, hit in enumerate(after) if not hit]
    for i, hit in zip(missed, _killed([(*mutants[i], ["tests"]) for i in missed], timeout, workers)):
        after[i] = hit
    before = _killed([(s, m, EARLIER_TESTS) for s, m in mutants], timeout, workers)
    rows = [
        {**_describe(s, m), "killed_before": b, "killed_after": a or b} for (s, m), a, b in zip(mutants, after, before)
    ]
    report = {
        "total_mutants": len(rows),
        "killed_before": sum(r["killed_before"] for r in rows),
        "killed_after": sum(r["killed_after"] for r in rows),
        "mutants": rows,
    }
    print(f"boundary mutants killed: {report['killed_before']} -> {report['killed_after']} of {len(rows)}")
    _save(report, "self_mutation_boundary.json")
    return 0


def run_final(timeout: int, workers: int) -> int:
    """Mutation score of today's code, including the module that talks to the LLM."""
    jobs, llm_before = [], []
    for module, tests in FINAL_TARGETS.items():
        source = (ROOT / "src" / "rtp_tool" / module).read_text(encoding="utf-8")
        for mutant in generate_mutants(source, f"src/rtp_tool/{module}"):
            jobs.append((source, mutant, tests))
            if module == "llm_prioritizer.py":
                llm_before.append((source, mutant, LLM_EARLIER_TESTS))
    killed = _killed(jobs, timeout, workers)
    modules: dict[str, dict] = {}
    for (_, mutant, _), hit in zip(jobs, killed):
        entry = modules.setdefault(Path(mutant.rel_file).name, {"mutants": 0, "killed": 0})
        entry["mutants"] += 1
        entry["killed"] += hit
    modules["llm_prioritizer.py"]["killed_before_audit"] = sum(_killed(llm_before, timeout, workers))
    for module, entry in modules.items():
        print(f"  {module:<27} {entry}", flush=True)
    _save(
        {
            "modules": modules,
            "total_mutants": len(jobs),
            "total_killed": sum(killed),
            "survivors": [_describe(s, m) for (s, m, _), hit in zip(jobs, killed) if not hit],
        },
        "self_mutation_score_final.json",
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--boundary", action="store_true", help="Only run the boundary check")
    parser.add_argument("--final", action="store_true", help="Only measure today's code, LLM module included")
    parser.add_argument("--workers", type=int, default=3, help="Parallel copies for --boundary and --final")
    parser.add_argument(
        "--baseline",
        action="store_true",
        help="Leave out tests/test_mutation_survivors.py to reproduce the score before those tests were added",
    )
    args = parser.parse_args()
    if args.boundary:
        return run_boundary(args.timeout, args.workers)
    if args.final:
        return run_final(args.timeout, args.workers)

    report: dict = {"modules": {}, "survivors": []}
    with tempfile.TemporaryDirectory(prefix="rtp_selfmut_") as tmp:
        work = Path(tmp) / "copy"
        _copy_project(work)

        total = killed = 0
        for module, test_files in TARGETS.items():
            path = work / "src" / "rtp_tool" / module
            with path.open("r", encoding="utf-8", newline="") as f:
                source = f.read()
            if not args.baseline:
                test_files = [*test_files, SURVIVOR_TESTS]
            if _run(work, test_files, args.timeout) != "passed":
                raise RuntimeError(f"tests for {module} are not green before mutation")
            mutants = generate_mutants(source, f"src/rtp_tool/{module}")
            mod_killed = 0
            for mutant in mutants:
                with path.open("w", encoding="utf-8", newline="") as f:
                    f.write(apply_mutant(source, mutant))
                outcome = _run(work, test_files, args.timeout)
                if outcome == "passed":
                    report["survivors"].append(
                        {**mutant.to_dict(), "original": mutant.original.strip(), "replacement": mutant.replacement.strip()}
                    )
                else:
                    mod_killed += 1
            with path.open("w", encoding="utf-8", newline="") as f:
                f.write(source)
            score = round(mod_killed / len(mutants), 4) if mutants else None
            report["modules"][module] = {"mutants": len(mutants), "killed": mod_killed, "mutation_score": score}
            total += len(mutants)
            killed += mod_killed
            print(f"  {module:<24} {mod_killed}/{len(mutants)} killed ({score})", flush=True)

    report["total_mutants"] = total
    report["total_killed"] = killed
    report["mutation_score"] = round(killed / total, 4) if total else None
    name = "self_mutation_score_before.json" if args.baseline else "self_mutation_score.json"
    out_path = ROOT / "benchmarks" / "results" / name
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"mutation score {killed}/{total} = {report['mutation_score']}; saved {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
