"""Mutation score of rtp-tool's own unit tests, using rtp_tool.mutation on rtp_tool itself.

The package and tests are copied to a temporary folder first, so the working
tree is never modified. Writes ``benchmarks/results/self_mutation_score.json``
(or ``self_mutation_score_before.json`` with ``--baseline``).

``--boundary`` is a second, smaller check: it only moves limits by one step
(``<`` to ``<=`` and so on) in every module of the package and runs the whole
suite, once without and once with the boundary tests. It writes
``self_mutation_boundary.json``.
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
# Written after the boundary check; leaving them out reproduces the state before.
BOUNDARY_TESTS = ["tests/test_boundaries.py", "tests/test_bug_regressions.py"]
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


def run_boundary(timeout: int, workers: int) -> int:
    """Check every boundary mutant of the package with the suite before and after the boundary tests."""
    mutants = []
    for path in sorted((ROOT / "src" / "rtp_tool").glob("*.py")):
        source = path.read_text(encoding="utf-8")
        mutants += [(source, m) for m in boundary_mutants(source, f"src/rtp_tool/{path.name}")]

    with tempfile.TemporaryDirectory(prefix="rtp_selfmut_") as tmp:
        folders: queue.Queue[Path] = queue.Queue()
        for idx in range(workers):
            _copy_project(Path(tmp) / str(idx))
            folders.put(Path(tmp) / str(idx))

        def outcome(source: str, mutant: Mutant, tests: list[str]) -> str:
            work = folders.get()
            path = work / mutant.rel_file
            original = path.read_bytes()
            try:
                path.write_text(apply_mutant(source, mutant), encoding="utf-8", newline="\n")
                return _run(work, tests, timeout)
            finally:
                path.write_bytes(original)
                folders.put(work)

        def check(item: tuple[str, Mutant]) -> dict:
            source, mutant = item
            killed_after = outcome(source, mutant, BOUNDARY_TESTS) != "passed"
            killed_before = outcome(source, mutant, ["tests", *(f"--ignore={t}" for t in BOUNDARY_TESTS)]) != "passed"
            line = source.split("\n")[mutant.lineno - 1].strip()
            print(f"  {mutant.mutant_id}: before={killed_before} after={killed_before or killed_after}", flush=True)
            return {"mutant_id": mutant.mutant_id, "line": line, "original": mutant.original.strip(),
                    "replacement": mutant.replacement.strip(), "killed_before": killed_before,
                    "killed_after": killed_before or killed_after}

        with ThreadPoolExecutor(max_workers=workers) as pool:
            rows = list(pool.map(check, mutants))

    report = {
        "total_mutants": len(rows),
        "killed_before": sum(r["killed_before"] for r in rows),
        "killed_after": sum(r["killed_after"] for r in rows),
        "mutants": rows,
    }
    out_path = ROOT / "benchmarks" / "results" / "self_mutation_boundary.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"boundary mutants killed: {report['killed_before']} -> {report['killed_after']} of {len(rows)}; saved {out_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--boundary", action="store_true", help="Only run the boundary check")
    parser.add_argument("--workers", type=int, default=3, help="Parallel copies for --boundary")
    parser.add_argument(
        "--baseline",
        action="store_true",
        help="Leave out tests/test_mutation_survivors.py to reproduce the score before those tests were added",
    )
    args = parser.parse_args()
    if args.boundary:
        return run_boundary(args.timeout, args.workers)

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
