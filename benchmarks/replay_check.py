"""Re-run a few Study 2 cases from their stored orders and compare with the stored results.

GitHub Actions runs this on every push, so the reported ranks are also checked on
another machine and operating system. No LLM is called: Claude's order is replayed.

    python benchmarks/replay_check.py                    # three cases, about one minute
    python benchmarks/replay_check.py --cases mut_06
"""

from __future__ import annotations

import argparse
import json

from rtp_tool.metrics import compute_metrics
from rtp_tool.pytest_runner import collect_tests, run_ordered_tests
from run_mutation_study import DEFAULT_REPO, OUT_DIR, PYTEST_ARGS, _Applied, _bundle_path, _load_cases, _mutant_from


def _names_on_this_machine(stored: list[str]) -> dict[str, str]:
    """Map stored test names to the ones collected here.

    A few parametrized names contain values that look different on another
    platform. Those are matched by their place in the default order.
    """
    current = collect_tests(DEFAULT_REPO, pytest_args=PYTEST_ARGS)
    if len(current) != len(stored):
        raise SystemExit(f"expected {len(stored)} tests, found {len(current)}; is TOMLKit at the commit named in the README?")
    known = set(stored)
    for old, new in zip(stored, current):
        if old != new:
            if new in known:
                raise SystemExit(f"the default order differs from the stored one at {new}")
            print(f"named differently here: {old!r} -> {new!r}")
    return dict(zip(stored, current))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    # Three different source files, and cases where the orderings disagree.
    parser.add_argument("--cases", nargs="+", default=["mut_12", "mut_31", "mut_40"])
    args = parser.parse_args()

    cases = {c["case_id"]: c for c in _load_cases()["cases"]}
    summary = json.loads((OUT_DIR / "mutation_summary_claude40.json").read_text(encoding="utf-8"))
    stored = {c["case_id"]: c["strategies"] for c in summary["cases"]}
    claude = json.loads((OUT_DIR / "claude" / "orders.json").read_text(encoding="utf-8"))
    all_tests = json.loads((OUT_DIR / "all_tests.json").read_text(encoding="utf-8"))

    name = _names_on_this_machine(all_tests)
    different = 0
    print(f"{'case':<8}{'order':<12}{'first failure':>14}{'APFD':>10}   stored result")
    for case_id in args.cases:
        bundle = json.loads(_bundle_path(case_id).read_text(encoding="utf-8"))
        heads = {
            "original": [],
            "rule": bundle["rule_candidates"],
            "additional": bundle["additional_candidates"],
            "lexical": bundle["lexical_candidates"],
            "llm_claude": claude[case_id][0]["candidate_order"],
        }
        with _Applied(DEFAULT_REPO, _mutant_from(cases[case_id])):
            for strategy, head in heads.items():
                chosen = set(head)
                order = [name[t] for t in head + [t for t in all_tests if t not in chosen]]
                metrics = compute_metrics(run_ordered_tests(DEFAULT_REPO, order, pytest_args=PYTEST_ARGS), order)
                expected = stored[case_id][strategy]["runs"][0]
                same = (metrics.first_fail_rank, metrics.apfd) == (expected["first_fail_rank"], expected["apfd"])
                different += not same
                note = "same" if same else f"DIFFERENT: {expected['first_fail_rank']} / {expected['apfd']}"
                print(f"{case_id:<8}{strategy:<12}{metrics.first_fail_rank!s:>14}{metrics.apfd!s:>10}   {note}", flush=True)
    print(f"{different} result(s) differ from the report" if different else "all results match the report")
    return 1 if different else 0


if __name__ == "__main__":
    raise SystemExit(main())
