"""Discover and bi-directionally verify independent TOMLKit bug-fix cases.

Each accepted case C satisfies:
1. Modifies both `tomlkit/*.py` and `tests/*.py`.
2. At commit C (fix applied), the pytest suite passes cleanly (0 failures).
3. At commit C with `tomlkit/` reverted to C~1 (tests kept at C), at least 1 test fails.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

from rtp_tool.diff_parser import get_git_diff, parse_unified_diff
from rtp_tool.pytest_runner import collect_tests, run_ordered_tests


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


def _candidate_commits(repo: Path, max_scan: int = 200) -> list[dict]:
    log_proc = _git(repo, "log", f"-n{max_scan}", "--no-merges", "--format=%H%x09%ad%x09%s", "--date=short")
    candidates: list[dict] = []
    for line in log_proc.stdout.splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        sha, date_str, subject = parts
        files_proc = _git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", sha)
        files = [f.strip() for f in files_proc.stdout.splitlines() if f.strip()]
        src_files = [f for f in files if f.startswith("tomlkit/") and f.endswith(".py")]
        test_files = [f for f in files if f.startswith("tests/") and f.endswith(".py") and "toml_tests" not in f]
        if not src_files or not test_files:
            continue
        candidates.append(
            {
                "commit": sha,
                "short_commit": sha[:7],
                "date": date_str,
                "subject": subject,
                "source_files": sorted(src_files),
                "test_files": sorted(test_files),
            }
        )
    return candidates


def _pytest_args(repo: Path) -> list[str]:
    if (repo / "tests" / "test_toml_tests.py").exists():
        return ["--ignore=tests/test_toml_tests.py"]
    return []


def discover(repo: Path, target_count: int = 12, max_scan: int = 200) -> list[dict]:
    repo = repo.resolve()
    orig_ref = _git(repo, "rev-parse", "HEAD").stdout.strip()
    verified: list[dict] = []

    try:
        candidates = _candidate_commits(repo, max_scan=max_scan)
        print(f"Found {len(candidates)} candidate commits touching both tomlkit/ and tests/.")

        for cand in candidates:
            if len(verified) >= target_count:
                break
            sha = cand["commit"]
            parent = f"{sha}~1"
            print(f"Checking {cand['short_commit']} ({cand['date']}): {cand['subject'][:70]}", flush=True)

            _git(repo, "checkout", "-f", sha)
            _git(repo, "clean", "-fd")
            p_args = _pytest_args(repo)

            # Confirm fixed version passes completely.
            pass_proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", *p_args],
                cwd=str(repo),
                env={**__import__("os").environ, "PYTHONPATH": str(repo)},
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
            )
            if pass_proc.returncode != 0:
                print(f"  -> SKIP: fixed commit did not pass (exit={pass_proc.returncode})", flush=True)
                continue

            # Revert ONLY tomlkit/ to parent commit while keeping tests/ at fixed commit.
            res_co = _git(repo, "checkout", parent, "--", "tomlkit/", check=False)
            if res_co.returncode != 0:
                print(f"  -> SKIP: git checkout parent tomlkit/ failed ({res_co.stderr.strip()[:120]})", flush=True)
                _git(repo, "checkout", "-f", sha, check=False)
                continue
            _git(repo, "reset", "HEAD", "--", "tomlkit/")
            raw_diff = get_git_diff(repo, pathspecs=["tomlkit/"])
            diff = parse_unified_diff(raw_diff)
            if diff.diff_category != "code_change":
                print("  -> SKIP: reverted diff has no python code change", flush=True)
                _git(repo, "checkout", "-f", sha)
                continue

            fail_proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", *p_args],
                cwd=str(repo),
                env={**__import__("os").environ, "PYTHONPATH": str(repo)},
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
            )
            if fail_proc.returncode == 0:
                print("  -> SKIP: reverting tomlkit/ did not cause test failure", flush=True)
                _git(repo, "checkout", "-f", sha)
                continue

            # Collect exact metadata about failing tests in original order.
            all_tests = collect_tests(repo, pytest_args=p_args)
            exec_res = run_ordered_tests(repo, all_tests, pytest_args=p_args)
            if not exec_res.failed_records:
                print("  -> SKIP: no call-phase failure recorded", flush=True)
                _git(repo, "checkout", "-f", sha)
                continue

            case = {
                **cand,
                "case_id": f"tomlkit_{len(verified) + 1:02d}_{cand['short_commit']}",
                "parent_commit": _git(repo, "rev-parse", parent).stdout.strip(),
                "changed_code_lines": diff.total_changed_code_lines,
                "changed_code_files": diff.changed_code_files,
                "total_tests": len(exec_res.records),
                "total_failures": len(exec_res.failed_records),
                "original_first_fail_rank": exec_res.first_fail_record.rank,
                "failing_tests": [r.nodeid for r in exec_res.failed_records],
                "pytest_args": p_args,
            }
            verified.append(case)
            print(
                f"  -> VERIFIED [{len(verified)}/{target_count}]: "
                f"{case['total_failures']} fail(s), orig_rank={case['original_first_fail_rank']}/{case['total_tests']}, "
                f"diff_lines={case['changed_code_lines']}",
                flush=True,
            )
    finally:
        _git(repo, "checkout", "-f", orig_ref, check=False)
        _git(repo, "clean", "-fd", check=False)

    return verified


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default="benchmarks/repos/tomlkit")
    parser.add_argument("--output", default="benchmarks/tomlkit_cases.json")
    parser.add_argument("--target", type=int, default=12)
    parser.add_argument("--max-scan", type=int, default=200)
    args = parser.parse_args()

    cases = discover(Path(args.repo), target_count=args.target, max_scan=args.max_scan)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(cases, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {len(cases)} verified cases to {out}")
    return 0 if len(cases) >= 10 else 1


if __name__ == "__main__":
    raise SystemExit(main())
