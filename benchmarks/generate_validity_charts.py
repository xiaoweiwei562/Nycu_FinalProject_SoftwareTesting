"""Main figures shared by the report and the slides (drawn at slide size, so font sizes are real points).

fig6  Study 1: position of the first failing test per case, as a coloured table
fig7  Study 2: where the first failing test lands
fig8  time until the first failure shows up
fig9  opening example: 822 tests in the default order
fig10 the live demo case (mut_06): expected result of benchmarks/live_demo.py
"""

from __future__ import annotations

import json
from pathlib import Path
import statistics

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

plt.rcParams["font.sans-serif"] = ["Microsoft JhengHei", "PingFang TC", "Noto Sans CJK TC", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "benchmarks" / "results"
FIG = ROOT / "docs" / "figures"
WIDTH_IN = 11.97  # usable width of a slide
INK, SOFT, NAVY = "#111827", "#475569", "#1B437A"

# The same names are used in the report, the slides and the live demo.
NAMES = {
    "original": "原本順序 (original)",
    "rule": "看 coverage 排 (rule)",
    "additional": "rule 加強版 (additional)",
    "lexical": "只比對名稱 (lexical)",
    "llm_20b": "LLM: gpt-oss-20b",
    "llm_120b": "LLM: gpt-oss-120b",
    "llm_claude": "LLM: Claude Sonnet 5.5",
}


def _save(fig, name: str) -> None:
    FIG.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG / name, dpi=220, facecolor="#FFFFFF")
    plt.close(fig)


def _canvas(height_in: float):
    fig = plt.figure(figsize=(WIDTH_IN, height_in), facecolor="#FFFFFF")
    ax = fig.add_axes((0, 0, 1, 1))
    ax.axis("off")
    return fig, ax


def _rank_colours(rank: float) -> tuple[str, str]:
    """Background and text colour: the darker the green, the earlier the failure is found."""
    if rank == 1:
        return "#15803D", "#FFFFFF"
    if rank <= 5:
        return "#BBE5C8", INK
    if rank <= 50:
        return "#FDECC0", INK
    return "#F8D3CB", INK


def fig6_study1_ranks(main_cases: list[dict], validity: dict) -> None:
    rows = validity["study1_fix_commit_replay"]["cases"]
    s1 = validity["study1_fix_commit_replay"]

    def mean_apfd(key: str) -> float:
        return statistics.mean(c["strategies"][key]["summary"]["apfd"]["median"] for c in main_cases)

    table = [
        ("original", [c["strategies"]["original"]["summary"]["first_fail_rank"]["median"] for c in main_cases], mean_apfd("original")),
        ("rule", [r["rule_rank"] for r in rows], mean_apfd("rule")),
        ("additional", [r["additional_rank"] for r in rows], s1["additional_mean_apfd"]),
        ("lexical", [r["lexical_rank"] for r in rows], s1["lexical_mean_apfd"]),
        ("llm_120b", [r["llm_rank"] for r in rows], mean_apfd("llm")),
        ("llm_claude", [r["claude_rank"] for r in rows], s1["claude"]["mean_apfd"]),
    ]
    empty = [r["candidate_count"] == 0 for r in rows]

    label_w, cell_w, last_w, head_h, row_h, foot_h = 206, 45, 116, 44, 32, 24
    width = label_w + cell_w * len(rows) + last_w
    height = head_h + row_h * len(table) + foot_h
    fig, ax = _canvas(WIDTH_IN * height / width)
    ax.set_xlim(0, width)
    ax.set_ylim(height, 0)
    ax.text(8, head_h / 2, "第一個失敗的測試\n排在第幾個", va="center", fontsize=12.5, color=SOFT, linespacing=1.25)
    for i, row in enumerate(rows):
        ax.text(label_w + cell_w * (i + 0.5), head_h / 2, "#" + row["case_id"].split("_")[1], ha="center", va="center",
                fontsize=13, color=SOFT)
    ax.text(width - last_w / 2, head_h / 2, "平均分數\n(APFD)", ha="center", va="center", fontsize=12.5, color=SOFT, linespacing=1.25)
    for y_idx, (key, ranks, apfd) in enumerate(table):
        top = head_h + row_h * y_idx
        ax.text(8, top + row_h / 2, NAMES[key], va="center", fontsize=13.5, color=INK, fontweight="bold")
        for i, rank in enumerate(ranks):
            back, ink = ("#E5E7EB", SOFT) if empty[i] else _rank_colours(rank)
            ax.add_patch(Rectangle((label_w + cell_w * i + 1.5, top + 1.5), cell_w - 3, row_h - 3, color=back, lw=0))
            ax.text(label_w + cell_w * (i + 0.5), top + row_h / 2, f"{rank:.0f}", ha="center", va="center", fontsize=14, color=ink)
        ax.text(width - last_w / 2, top + row_h / 2, f"{apfd:.2f}", ha="center", va="center", fontsize=16, color=NAVY, fontweight="bold")
    legend_y = height - foot_h / 2
    x = 8.0
    for back, text in (("#15803D", "第 1 個"), ("#BBE5C8", "第 2 到 5 個"), ("#FDECC0", "第 6 到 50 個"), ("#F8D3CB", "第 51 個以後"),
                       ("#E5E7EB", "#07 沒有測試跑過改到的那一行，全部照原本順序")):
        ax.add_patch(Rectangle((x, legend_y - 7), 14, 14, color=back, lw=0))
        ax.text(x + 19, legend_y, text, va="center", fontsize=11.5, color=SOFT)
        x += 34 + 11.6 * len(text)
    _save(fig, "fig6_study1_ranks.png")


def fig7_study2_positions(mutation: dict, validity: dict) -> None:
    per = validity["study2_seeded_regressions"]["per_strategy"]
    cases = mutation["cases"]
    n = len(cases)
    label_w, bar_w, last_w, head_h, row_h = 206, 560, 116, 44, 30
    width, height = label_w + bar_w + last_w, head_h + row_h * len(NAMES) + 4
    fig, ax = _canvas(WIDTH_IN * height / width)
    ax.set_xlim(0, width)
    ax.set_ylim(height, 0)
    ax.text(8, head_h / 2, f"{n} 個改壞的案例\n第幾個測試才發現", va="center", fontsize=12.5, color=SOFT, linespacing=1.25)
    segments = (("第 1 個就發現", NAVY, "#FFFFFF"), ("第 2 到 5 個", "#93B4DB", INK), ("第 6 個以後", "#E2E8F0", SOFT))
    x = label_w + 4.0
    for text, back, _ in segments:
        ax.add_patch(Rectangle((x, head_h / 2 - 7), 14, 14, color=back, lw=0))
        ax.text(x + 20, head_h / 2, text, va="center", fontsize=12.5, color=SOFT)
        x += 150
    ax.text(width - last_w / 2, head_h / 2, "平均分數\n(APFD)", ha="center", va="center", fontsize=12.5, color=SOFT, linespacing=1.25)
    for y_idx, key in enumerate(NAMES):
        ranks = [c["strategies"][key]["summary"]["first_fail_rank"]["median"] for c in cases]
        first = sum(r == 1 for r in ranks)
        near = sum(1 < r <= 5 for r in ranks)
        top = head_h + row_h * y_idx
        ax.text(8, top + row_h / 2, NAMES[key], va="center", fontsize=13.5, color=INK, fontweight="bold")
        left = float(label_w)
        for count, (_, back, ink) in zip((first, near, n - first - near), segments):
            size = bar_w * count / n
            ax.add_patch(Rectangle((left, top + 3.5), max(size - 1.5, 0), row_h - 7, color=back, lw=0))
            if count:
                ax.text(left + size / 2, top + row_h / 2, str(count), ha="center", va="center", fontsize=14, color=ink, fontweight="bold")
            left += size
        ax.text(width - last_w / 2, top + row_h / 2, f"{per[key]['mean_apfd']:.3f}", ha="center", va="center", fontsize=15.5,
                color=NAVY, fontweight="bold")
    _save(fig, "fig7_study2_positions.png")


def fig8_wait_time(main_cases: list[dict]) -> None:
    def median_time(key: str) -> float:
        return statistics.median(c["strategies"][key]["summary"]["time_to_first_failure_sec"]["median"] for c in main_cases)

    rows = [("original", median_time("original"), "#9CA3AF"), ("rule", median_time("rule"), NAVY), ("llm_120b", median_time("llm"), "#B45309")]
    label_w, bar_w, head_h, row_h = 206, 560, 34, 40
    width, height = label_w + bar_w + 116, head_h + row_h * len(rows) + 4
    fig, ax = _canvas(WIDTH_IN * height / width)
    ax.set_xlim(0, width)
    ax.set_ylim(height, 0)
    ax.text(8, head_h / 2, "從開始到看到第一個失敗，要等幾秒 (12 個案例的中位數)", va="center", fontsize=13, color=SOFT)
    longest = max(value for _, value, _ in rows)
    for y_idx, (key, value, colour) in enumerate(rows):
        top = head_h + row_h * y_idx
        ax.text(8, top + row_h / 2, NAMES[key], va="center", fontsize=14, color=INK, fontweight="bold")
        size = bar_w * value / longest
        ax.add_patch(Rectangle((label_w, top + 6), size, row_h - 12, color=colour, lw=0))
        note = "   幾乎都在等 LLM 回答" if key == "llm_120b" else ""
        if note:
            ax.text(label_w + size / 2, top + row_h / 2, note.strip(), ha="center", va="center", fontsize=14, color="#FFFFFF", fontweight="bold")
        ax.text(label_w + size + 8, top + row_h / 2, f"{value:.2f} 秒", va="center", fontsize=16, color=colour, fontweight="bold")
    _save(fig, "fig8_wait_time.png")


def fig9_default_order(mutation: dict) -> None:
    case = next(c for c in mutation["cases"] if c["case_id"] == "mut_06")
    total = case["total_tests"]
    rank = case["strategies"]["original"]["summary"]["first_fail_rank"]["median"]
    width, height = 862.0, 96.0
    fig, ax = _canvas(WIDTH_IN * height / width)
    ax.set_xlim(0, width)
    ax.set_ylim(height, 0)
    left, right, top, bar_h = 8.0, width - 8.0, 40.0, 26.0
    hit = left + (right - left) * rank / total
    ax.add_patch(Rectangle((left, top), hit - left, bar_h, color="#CBD5E1", lw=0))
    ax.add_patch(Rectangle((hit, top), right - hit, bar_h, color="#F1F5F9", lw=0))
    ax.add_patch(Rectangle((hit - 3, top - 7), 6, bar_h + 14, color="#B91C1C", lw=0))
    ax.text((left + hit) / 2, top + bar_h / 2, f"前面 {rank - 1:.0f} 個測試全部通過，看起來一切正常", ha="center", va="center", fontsize=14, color=INK)
    ax.text(right, 14, f"第 {rank:.0f} 個才發現程式壞了", ha="right", va="center", fontsize=16, color="#B91C1C", fontweight="bold")
    ax.text(left, top + bar_h + 16, "第 1 個", ha="left", va="center", fontsize=12, color=SOFT)
    ax.text(right, top + bar_h + 16, f"第 {total} 個", ha="right", va="center", fontsize=12, color=SOFT)
    _save(fig, "fig9_default_order.png")


def fig10_demo_result(mutation: dict) -> None:
    case = next(c for c in mutation["cases"] if c["case_id"] == "mut_06")
    total = case["total_tests"]
    keys = ["original", "rule", "additional", "lexical", "llm_claude"]
    label_w, rank_w, bar_w, head_h, row_h = 216, 92, 554, 34, 32
    width, height = label_w + rank_w + bar_w, head_h + row_h * len(keys) + 4
    fig, ax = _canvas(WIDTH_IN * height / width)
    ax.set_xlim(0, width)
    ax.set_ylim(height, 0)
    ax.text(8, head_h / 2, f"預期結果：跑到第幾個測試才發現程式壞了 (全部 {total} 個)", va="center", fontsize=14, color=SOFT)
    for y_idx, key in enumerate(keys):
        rank = case["strategies"][key]["summary"]["first_fail_rank"]["median"]
        middle = head_h + row_h * (y_idx + 0.5)
        late = rank > 5
        ax.text(8, middle, NAMES[key], va="center", fontsize=14, color=INK, fontweight="bold")
        ax.text(label_w + rank_w - 12, middle, f"第 {rank:.0f} 個", ha="right", va="center", fontsize=16,
                color="#B91C1C" if late else "#15803D", fontweight="bold")
        ax.add_patch(Rectangle((label_w + rank_w, middle - 9), max(bar_w * rank / total, 5), 18,
                               color="#F3B4AB" if late else "#15803D", lw=0))
    _save(fig, "fig10_demo_result.png")


def main() -> int:
    validity = json.loads((RES / "validity_summary.json").read_text(encoding="utf-8"))
    mutation = json.loads((RES / "mutation" / "mutation_summary.json").read_text(encoding="utf-8"))
    main_cases = json.loads((RES / "original_rule_llm_summary.json").read_text(encoding="utf-8"))["cases"]
    fig6_study1_ranks(main_cases, validity)
    fig7_study2_positions(mutation, validity)
    fig8_wait_time(main_cases)
    fig9_default_order(mutation)
    fig10_demo_result(mutation)
    print(f"Saved fig6 to fig10 to {FIG}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
