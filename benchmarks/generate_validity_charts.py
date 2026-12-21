"""Charts for the name-overlap control (Study 1) and the seeded-regression study (Study 2)."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

plt.rcParams["font.sans-serif"] = ["Microsoft JhengHei", "PingFang TC", "Noto Sans CJK TC", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "benchmarks" / "results"
FIG = ROOT / "docs" / "figures"
COLORS = {
    "original": "#9CA3AF",
    "rule": "#1B437A",
    "lexical": "#B45309",
    "llm_20b": "#475569",
    "llm_120b": "#0F766E",
    "llm_claude": "#7C3AED",
    "rrf_120b": "#0E7490",
    "rrf_20b": "#64748B",
}
LABELS = {
    "original": "original",
    "rule": "rule",
    "lexical": "name overlap\n(no LLM)",
    "llm_20b": "llm 20B",
    "llm_120b": "llm 120B",
    "llm_claude": "llm Claude\nSonnet 5.5",
    "rrf_120b": "RRF\n(rule + 120B)",
    "rrf_20b": "RRF\n(rule + 20B)",
}


def _style(ax) -> None:
    ax.set_facecolor("#FFFFFF")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#CBD5E1")
    ax.tick_params(colors="#334155")
    ax.grid(axis="y", linestyle="-", linewidth=0.6, color="#E2E8F0")
    ax.set_axisbelow(True)


def fig6_study1_name_overlap(summary: dict, out_path: Path) -> None:
    rows = summary["study1_fix_commit_replay"]["cases"]
    labels = ["#" + r["case_id"].split("_")[1] for r in rows]
    x = np.arange(len(rows))
    series = [("rule", "rule_rank", "rule (line overlap)"), ("lexical", "lexical_rank", "name overlap (no LLM)"),
              ("llm_120b", "llm_rank", "llm (gpt-oss-120b)")]
    if "claude_rank" in rows[0]:
        series.append(("llm_claude", "claude_rank", "llm (Claude Sonnet 5.5)"))
    w = 0.8 / len(series)
    fig, ax = plt.subplots(figsize=(11.2, 4.2), dpi=300, facecolor="#FFFFFF")
    for i, (key, col, label) in enumerate(series):
        vals = [r[col] for r in rows]
        offset = (i - (len(series) - 1) / 2) * w
        bars = ax.bar(x + offset, vals, width=w, color=COLORS[key], label=label)
        for bar, val in zip(bars, vals):
            ax.text(bar.get_x() + bar.get_width() / 2, val * 1.12, f"{val:.0f}", ha="center", va="bottom",
                    fontsize=6.2, color=COLORS[key])
    for i, r in enumerate(rows):
        if r["candidate_count"] == 0:
            ax.text(i, r["rule_rank"] * 1.9, "0 candidates:\nall fall back to\noriginal order", ha="center",
                    va="bottom", fontsize=6.5, color="#64748B")
    ax.set_yscale("log")
    ax.set_ylim(0.8, 4000)
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylabel("First-Fail Rank (log scale, lower is better)", color="#334155")
    ax.set_title("Study 1 (fix-commit replay): first-fail rank per case", fontsize=12.5, color="#111827", pad=26)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=4, frameon=False, fontsize=9)
    _style(ax)
    fig.tight_layout()
    fig.savefig(out_path, facecolor="#FFFFFF")
    plt.close(fig)


def fig7_study2_seeded(summary: dict, mutation: dict, out_path: Path) -> None:
    s2 = summary["study2_seeded_regressions"]
    strategies = [s for s in ("original", "rule", "lexical", "llm_20b", "llm_120b", "llm_claude", "rrf_120b") if s in s2["per_strategy"]]
    n = s2["num_cases"]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.4, 4.6), dpi=300, facecolor="#FFFFFF",
                                   gridspec_kw={"width_ratios": [1.0, 1.0]})

    means = [s2["per_strategy"][s]["mean_apfd"] for s in strategies]
    bars = ax1.bar(range(len(strategies)), means, width=0.62, color=[COLORS[s] for s in strategies])
    for bar, val in zip(bars, means):
        ax1.text(bar.get_x() + bar.get_width() / 2, val + 0.012, f"{val:.4f}", ha="center", va="bottom",
                 fontsize=9, color="#111827")
    ax1.set_xticks(range(len(strategies)))
    ax1.set_xticklabels([LABELS[s] for s in strategies], fontsize=9)
    ax1.set_ylim(0, 1.12)
    ax1.set_ylabel(f"Mean APFD (n={n} seeded regressions)", color="#334155")
    ax1.set_title("(a) Mean APFD across strategies", fontsize=11.5, color="#111827")
    _style(ax1)

    shown = [s for s in strategies if s != "original"]
    first = [sum(1 for c in mutation["cases"] if c["strategies"][s]["summary"]["first_fail_rank"]["median"] == 1)
             for s in shown]
    top5 = [sum(1 for c in mutation["cases"] if 1 < c["strategies"][s]["summary"]["first_fail_rank"]["median"] <= 5)
            for s in shown]
    later = [n - a - b for a, b in zip(first, top5)]
    xs = np.arange(len(shown))
    ax2.bar(xs, first, width=0.62, color="#1B437A", label="first failure at rank 1")
    ax2.bar(xs, top5, width=0.62, bottom=first, color="#93B4DB", label="rank 2-5")
    ax2.bar(xs, later, width=0.62, bottom=[a + b for a, b in zip(first, top5)], color="#E2E8F0", label="rank > 5")
    for i, (a, b, c) in enumerate(zip(first, top5, later)):
        ax2.text(i, a / 2, str(a), ha="center", va="center", fontsize=10, color="#FFFFFF", fontweight="bold")
        if b:
            ax2.text(i, a + b / 2, str(b), ha="center", va="center", fontsize=9, color="#111827")
        if c:
            ax2.text(i, a + b + c / 2, str(c), ha="center", va="center", fontsize=9, color="#475569")
    ax2.set_xticks(xs)
    ax2.set_xticklabels([LABELS[s] for s in shown], fontsize=9)
    ax2.set_ylim(0, n * 1.0)
    ax2.set_ylabel("Number of seeded regressions", color="#334155")
    ax2.set_title("(b) Where the first failing test lands", fontsize=11.5, color="#111827", pad=24)
    ax2.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3, frameon=False, fontsize=8.8)
    _style(ax2)

    fig.tight_layout()
    fig.savefig(out_path, facecolor="#FFFFFF")
    plt.close(fig)


def main() -> int:
    summary = json.loads((RES / "validity_summary.json").read_text(encoding="utf-8"))
    mutation = json.loads((RES / "mutation" / "mutation_summary.json").read_text(encoding="utf-8"))
    FIG.mkdir(parents=True, exist_ok=True)
    fig6_study1_name_overlap(summary, FIG / "fig6_study1_name_overlap.png")
    fig7_study2_seeded(summary, mutation, FIG / "fig7_study2_seeded.png")
    print(f"Saved fig6 and fig7 to {FIG}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
