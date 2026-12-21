"""Live demo: break one line of TOMLKit on the spot and see which ordering notices first.

The broken line is case mut_06 of Study 2, so the ranks printed here can be compared with
the stored results used in the report. The script runs offline and always puts the file back.

    python benchmarks/live_demo.py                # about 15 seconds, no network
    python benchmarks/live_demo.py --ask-claude   # also ask Claude live (needs a logged-in CLI)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
import unicodedata

from rtp_tool.additional_prioritizer import prioritize_by_additional
from rtp_tool.coverage_mapper import build_coverage_map
from rtp_tool.diff_parser import get_git_diff, parse_unified_diff
from rtp_tool.lexical_prioritizer import prioritize_by_lexical
from rtp_tool.llm_prioritizer import LLMConfig, prioritize_by_llm
from rtp_tool.metrics import compute_metrics
from rtp_tool.mutation import Mutant, apply_mutant
from rtp_tool.pytest_runner import collect_tests, run_ordered_tests
from rtp_tool.rule_prioritizer import prioritize_by_rule

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT / "benchmarks" / "repos" / "tomlkit"
RESULTS = ROOT / "benchmarks" / "results" / "mutation"
CASE_ID = "mut_06"
PYTEST_ARGS = ["--ignore=tests/test_toml_tests.py"]
# On Windows one of TOMLKit's own tests rewrites this file with other line endings. The next run
# then covers slightly different lines, which is enough to change the "additional" order.
TEST_DATA = "tests/examples/example.toml"
LINE = "=" * 66
LABEL_WIDTH = 27
BAR_WIDTH = 20


class DemoError(RuntimeError):
    """A problem the presenter can fix; shown without a traceback."""


def text_width(text: str) -> int:
    """Terminal columns used by ``text`` (Chinese characters take two)."""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def pad(text: str, width: int) -> str:
    return text + " " * max(0, width - text_width(text))


def short_id(nodeid: str) -> str:
    """Nodeid without the folders above ``tests/``, so ids match wherever the clone lives."""
    path, _, name = nodeid.partition("::")
    return "tests/" + path.rsplit("tests/", 1)[-1] + "::" + name


def read_source(path: Path) -> str:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return handle.read()


def write_source(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def load_case() -> tuple[Mutant, dict[str, float]]:
    """Return the demo mutant and the first-fail ranks stored for the report."""
    cases = json.loads((ROOT / "benchmarks" / "mutation_cases.json").read_text(encoding="utf-8"))
    case = next(c for c in cases["cases"] if c["case_id"] == CASE_ID)
    fields = ("rel_file", "lineno", "col", "end_col", "operator", "original", "replacement")
    summary = json.loads((RESULTS / "mutation_summary.json").read_text(encoding="utf-8"))
    stored = next(c for c in summary["cases"] if c["case_id"] == CASE_ID)["strategies"]
    names = {"original": "original", "rule": "rule", "additional": "additional", "lexical": "lexical", "claude": "llm_claude"}
    ranks = {key: stored[name]["summary"]["first_fail_rank"]["median"] for key, name in names.items()}
    return Mutant(**{f: case[f] for f in fields}), ranks


def check_target(mutant: Mutant) -> str:
    """Make sure the clone is clean and return the original source of the file to break."""
    path = REPO / mutant.rel_file
    if not path.is_file():
        raise DemoError(f"找不到 {path}\n請先照 README 的「重跑實驗」下載 TOMLKit")
    changed = subprocess.run(
        ["git", "status", "--porcelain", "--", "tomlkit"],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    ).stdout.strip()
    if changed:
        raise DemoError(f"TOMLKit 的程式還留著別的改動:\n{changed}\n還原指令: git -C \"{REPO}\" checkout -- tomlkit")
    return read_source(path)


def restore_test_data() -> None:
    """Undo what TOMLKit's own tests leave behind, so every demo starts from the same state."""
    subprocess.run(["git", "checkout", "--quiet", "--", TEST_DATA], cwd=REPO, check=True, capture_output=True)


def run_demo(ask_claude: bool) -> int:
    mutant, stored_ranks = load_case()
    source = check_target(mutant)
    restore_test_data()
    path = REPO / mutant.rel_file

    print(f"\n{LINE}\n rtp-tool 現場示範: 當場改壞一行程式，看哪種排法最快發現\n{LINE}")

    print("\n[1/4] 先在沒壞的版本，記錄每個測試跑過哪幾行程式 ...", flush=True)
    cov_map = build_coverage_map(REPO, source_dir="tomlkit", pytest_args=PYTEST_ARGS)
    print(f"      完成: {cov_map.total_tests} 個測試，花了 {cov_map.build_time_sec:.0f} 秒")

    good_line = source.split("\n")[mutant.lineno - 1].strip()
    broken_source = apply_mutant(source, mutant)
    bad_line = broken_source.split("\n")[mutant.lineno - 1].strip()
    results: list[tuple[str, str, int]] = []
    try:
        write_source(path, broken_source)
        print(f"\n[2/4] 當場改壞 1 行: {mutant.rel_file} 第 {mutant.lineno} 行")
        print(f"      原本  {good_line}")
        print(f"      改壞  {bad_line}      <- 「等於」變成「不等於」", flush=True)

        diff = parse_unified_diff(get_git_diff(REPO, pathspecs=["tomlkit/"]))
        all_tests = collect_tests(REPO, pytest_args=PYTEST_ARGS)
        rule = prioritize_by_rule(diff, cov_map, all_tests)
        additional = prioritize_by_additional(rule, cov_map, all_tests)
        lexical = prioritize_by_lexical(diff, rule, all_tests)
        print(f"\n[3/4] 工具找出跑過這一行的測試: {len(all_tests)} 個裡面有 {len(rule.candidates)} 個")
        print("      接著用不同排法各跑一次完整測試 ...", flush=True)

        plan = [
            ("original", "原本順序 (original)", all_tests, []),
            ("rule", "看 coverage 排 (rule)", rule.ordered_tests, rule.candidates),
            ("additional", "rule 加強版 (additional)", additional.ordered_tests, additional.candidates),
            ("lexical", "只比對名稱 (lexical)", lexical.ordered_tests, lexical.candidates),
        ]
        label, order, note = _claude_step(ask_claude, diff, rule, all_tests)
        plan.append(("claude", label, order, rule.candidates))

        first_failing = ""
        for key, label, order, candidates in plan:
            execution = run_ordered_tests(REPO, order, pytest_args=PYTEST_ARGS)
            metrics = compute_metrics(execution, candidates)
            if metrics.first_fail_rank is None:
                raise DemoError(f"{label} 沒有任何測試失敗，請確認 TOMLKit 停在 README 指定的版本")
            results.append((key, label, metrics.first_fail_rank))
            if key == "rule":
                first_failing = short_id(execution.first_fail_record.nodeid).split("::", 1)[1]
            print(f"        {pad(label, LABEL_WIDTH)}跑完", flush=True)
    finally:
        write_source(path, source)
        restore_test_data()

    total = len(all_tests)
    print(f"\n[4/4] 結果: 跑到第幾個測試，才發現程式壞了？ (全部 {total} 個，越前面越好)\n")
    for _, label, rank in results:
        bar = "#" * max(1, round(BAR_WIDTH * rank / total))
        print(f"      {pad(label, LABEL_WIDTH)}第 {rank:>3} 個  {bar}")
    print(f"\n      抓到它的測試之一: {first_failing}")
    print(f"      {note}")

    different = [key for key, _, rank in results if rank != stored_ranks[key] and not (ask_claude and key == "claude")]
    if not different:
        print(f"      名次跟書面報告 Study 2 的 {CASE_ID} 一致，TOMLKit 的程式已經還原")
    elif different == ["additional"] and b"\r\n" not in (REPO / TEST_DATA).read_bytes():
        # The study ran on Windows; Linux and macOS check the test data out with other line endings.
        different = []
        print(f"      名次跟書面報告 Study 2 的 {CASE_ID} 一致，只有 additional 差一點: 這台電腦的換行格式跟實驗時")
        print("      (Windows) 不同，coverage 會有些微差異。TOMLKit 的程式已經還原")
    else:
        expected = "、".join(f"{key} {stored_ranks[key]:g}" for key in stored_ranks)
        print(f"      注意: 跟報告的紀錄不同 (報告是 {expected})，TOMLKit 的程式已經還原")
    print(f"{LINE}\n")
    return 1 if different else 0


def _claude_step(ask_claude: bool, diff, rule, all_tests: list[str]) -> tuple[str, list[str], str]:
    """Label, order and note for Claude: asked live, or replayed from the stored experiment answer."""
    if ask_claude:
        print("      現場問 Claude 怎麼排 ...", flush=True)
        config = LLMConfig(provider="claude_cli", timeout_sec=60.0)
        answer = prioritize_by_llm(diff, rule, all_tests, config=config, repo_path=REPO)
        if answer.fallback_used:
            return "Claude 沒回應，改用 rule", answer.ordered_tests, "Claude 這次沒有給出能用的答案，工具自動改用 rule 的順序"
        return "Claude 排 (llm)", answer.ordered_tests, f"Claude 是現場問的，等了 {answer.latency_sec:.0f} 秒；其他排法不用等"

    runs = json.loads((RESULTS / "claude" / "orders.json").read_text(encoding="utf-8"))[CASE_ID]
    stored = runs[0]
    current = {short_id(t): t for t in all_tests}
    head = [current[short_id(t)] for t in stored["candidate_order"] if short_id(t) in current]
    chosen = set(head)
    order = head + [t for t in all_tests if t not in chosen]
    note = f"Claude 用的是實驗時存下的答案，當時等了約 {stored['llm_latency_sec']:.0f} 秒；其他排法不用等"
    return "Claude 排 (llm)", order, note


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ask-claude", action="store_true", help="Ask Claude live instead of replaying its stored answer")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    started = time.perf_counter()
    try:
        code = run_demo(args.ask_claude)
    except DemoError as exc:
        print(f"\n示範沒有跑完: {exc}", file=sys.stderr)
        return 2
    print(f"全程 {time.perf_counter() - started:.0f} 秒")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
