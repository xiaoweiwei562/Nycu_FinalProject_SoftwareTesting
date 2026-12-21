"""Mutation score of rtp-tool's own unit tests, using rtp_tool.mutation on rtp_tool itself.

The package and tests are copied to a temporary folder first, so the working
tree is never modified. Writes ``benchmarks/results/self_mutation_score.json``
(or ``self_mutation_score_before.json`` with ``--baseline``).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from rtp_tool.mutation import apply_mutant, generate_mutants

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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument(
        "--baseline",
        action="store_true",
        help="Leave out tests/test_mutation_survivors.py to reproduce the score before those tests were added",
    )
    args = parser.parse_args()

    report: dict = {"modules": {}, "survivors": []}
    with tempfile.TemporaryDirectory(prefix="rtp_selfmut_") as tmp:
        work = Path(tmp)
        shutil.copytree(ROOT / "src", work / "src", ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
        shutil.copytree(ROOT / "tests", work / "tests", ignore=shutil.ignore_patterns("__pycache__"))
        (work / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n', encoding="utf-8")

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
