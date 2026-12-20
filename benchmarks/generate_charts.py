"""Generate minimalist academic charts (white/navy palette) from benchmark JSON."""

from __future__ import annotations

import json
from pathlib import Path
import statistics

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


plt.rcParams["font.sans-serif"] = [
    "Microsoft JhengHei",
    "PingFang TC",
    "Noto Sans CJK TC",
    "SimHei",
    "DejaVu Sans",
]
plt.rcParams["axes.unicode_minus"] = False

# Minimalist muted academic palette matching slide deck.
COLORS = {
    "original": "#9CA3AF",
    "rule": "#1B437A",
    "llm": "#0F766E",
    "api": "#B45309",
    "tokens": "#475569",
}


def _style_ax(ax) -> None:
    ax.set_facecolor("#FFFFFF")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#CBD5E1")
    ax.spines["bottom"].set_color("#CBD5E1")
    ax.tick_params(colors="#334155")
    ax.grid(axis="y", linestyle="-", linewidth=0.6, color="#E2E8F0")
    ax.set_axisbelow(True)


def short_label(case_id: str) -> str:
    parts = case_id.split("_")
    return f"#{parts[1]}\n{parts[2]}" if len(parts) >= 3 else case_id


def fig1_first_fail_rank(cases: list[dict], out_path: Path) -> None:
    labels = [short_label(c["case_id"]) for c in cases]
    orig = [c["strategies"]["original"]["summary"]["first_fail_rank"]["median"] for c in cases]
    rule = [c["strategies"]["rule"]["summary"]["first_fail_rank"]["median"] for c in cases]
    llm = [c["strategies"]["llm"]["summary"]["first_fail_rank"]["median"] for c in cases]

    x = np.arange(len(labels))
    w = 0.26

    fig, ax = plt.subplots(figsize=(11.2, 4.4), dpi=300, facecolor="#FFFFFF")
    ax.bar(x - w, orig, width=w, label="original (default)", color=COLORS["original"])
    b2 = ax.bar(x, rule, width=w, label="rule (line overlap)", color=COLORS["rule"])
    b3 = ax.bar(x + w, llm, width=w, label="llm (gpt-oss-120b)", color=COLORS["llm"])

    ax.set_yscale("log")
    ax.set_ylim(0.7, 2600)
    ax.set_ylabel("First-Fail Rank (log scale, lower is better)", fontsize=10, color="#1E293B")
    ax.set_title("12 TOMLKit cases: median first-fail rank (3 runs)", fontsize=12, fontweight="bold", color="#0F172A", pad=22)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.8)
    _style_ax(ax)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.005), frameon=False, fontsize=9, ncol=3)

    for bars in (b2, b3):
        for bar in bars:
            val = bar.get_height()
            if val <= 5 or val in (16, 32, 40, 128, 212):
                ax.text(
                    bar.get_x() + bar.get_width() / 2,
                    val * 1.13,
                    f"{int(val)}",
                    ha="center",
                    va="bottom",
                    fontsize=7,
                    color="#1E293B",
                )

    ax.text(6, 720, "no_candidates\nfallback", fontsize=6.8, color="#64748B", ha="center", va="bottom")

    fig.tight_layout()
    fig.savefig(out_path, dpi=300, facecolor="#FFFFFF")
    plt.close(fig)


def fig2_apfd_comparison(cases: list[dict], out_path: Path) -> None:
    labels = [short_label(c["case_id"]) for c in cases] + ["Mean", "Median"]
    orig = [c["strategies"]["original"]["summary"]["apfd"]["median"] for c in cases]
    rule = [c["strategies"]["rule"]["summary"]["apfd"]["median"] for c in cases]
    llm = [c["strategies"]["llm"]["summary"]["apfd"]["median"] for c in cases]

    orig_plot = orig + [statistics.mean(orig), statistics.median(orig)]
    rule_plot = rule + [statistics.mean(rule), statistics.median(rule)]
    llm_plot = llm + [statistics.mean(llm), statistics.median(llm)]

    x = np.arange(len(labels))
    w = 0.27

    fig, ax = plt.subplots(figsize=(11.6, 4.4), dpi=300, facecolor="#FFFFFF")
    ax.bar(x - w, orig_plot, width=w, label="original", color=COLORS["original"])
    ax.bar(x, rule_plot, width=w, label="rule", color=COLORS["rule"])
    ax.bar(x + w, llm_plot, width=w, label="llm", color=COLORS["llm"])

    ax.axvline(x=11.5, color="#94A3B8", linestyle="--", linewidth=1.0)
    ax.set_ylim(0, 1.14)
    ax.set_ylabel("APFD (higher is better)", fontsize=10, color="#1E293B")
    ax.set_title("APFD comparison per case and overall", fontsize=12, fontweight="bold", color="#0F172A", pad=12)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.6)
    _style_ax(ax)
    ax.legend(loc="lower left", frameon=False, fontsize=9.2, ncol=3)

    for idx in (12, 13):
        ax.text(idx - w, orig_plot[idx] + 0.02, f"{orig_plot[idx]:.3f}", ha="center", fontsize=6.4, color="#64748B")
        ax.text(idx, rule_plot[idx] + 0.02, f"{rule_plot[idx]:.3f}", ha="center", fontsize=6.4, color=COLORS["rule"], fontweight="bold")
        ax.text(idx + w, llm_plot[idx] + 0.02, f"{llm_plot[idx]:.3f}", ha="center", fontsize=6.4, color=COLORS["llm"], fontweight="bold")

    fig.tight_layout()
    fig.savefig(out_path, dpi=300, facecolor="#FFFFFF")
    plt.close(fig)


def fig3_ttff_breakdown(cases: list[dict], out_path: Path) -> None:
    labels = [short_label(c["case_id"]) for c in cases]
    orig_ttff = [c["strategies"]["original"]["summary"]["time_to_first_failure_sec"]["median"] for c in cases]
    rule_ttff = [c["strategies"]["rule"]["summary"]["time_to_first_failure_sec"]["median"] for c in cases]

    llm_api = []
    llm_exec = []
    for c in cases:
        s_llm = c["strategies"]["llm"]
        total_med = s_llm["summary"]["time_to_first_failure_sec"]["median"]
        api_med = statistics.median([m.get("llm_latency_sec", 0.0) for m in s_llm["meta"]])
        llm_api.append(api_med)
        llm_exec.append(max(0.0, total_med - api_med))

    x = np.arange(len(labels))
    w = 0.27

    fig, ax = plt.subplots(figsize=(11.2, 4.4), dpi=300, facecolor="#FFFFFF")
    ax.bar(x - w, orig_ttff, width=w, label="original TTFF", color=COLORS["original"])
    ax.bar(x, rule_ttff, width=w, label="rule TTFF", color=COLORS["rule"])
    ax.bar(x + w, llm_exec, width=w, label="llm: test execution", color=COLORS["llm"])
    ax.bar(x + w, llm_api, width=w, bottom=llm_exec, label="llm: API wait (incl. retry)", color=COLORS["api"])

    ax.set_ylabel("TTFF (seconds, lower is better)", fontsize=10, color="#1E293B")
    ax.set_title("Time-to-first-failure (TTFF) breakdown", fontsize=12, fontweight="bold", color="#0F172A", pad=12)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.8)
    _style_ax(ax)
    ax.legend(loc="upper left", frameon=False, fontsize=9, ncol=2)

    fig.tight_layout()
    fig.savefig(out_path, dpi=300, facecolor="#FFFFFF")
    plt.close(fig)


def fig4_top5_and_tokens(cases: list[dict], out_path: Path) -> None:
    labels = [f"#{c['case_id'].split('_')[1]}" for c in cases]
    rule_t5 = [c["strategies"]["rule"]["summary"]["top5_fault_ratio"]["median"] * 100 for c in cases]
    llm_t5 = [c["strategies"]["llm"]["summary"]["top5_fault_ratio"]["median"] * 100 for c in cases]
    tokens = [
        sum(m.get("prompt_tokens", 0) + m.get("completion_tokens", 0) for m in c["strategies"]["llm"]["meta"]) / 3.0
        for c in cases
    ]

    x = np.arange(len(labels))
    w = 0.35

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.8, 4.2), dpi=300, facecolor="#FFFFFF")

    ax1.bar(x - w / 2, rule_t5, width=w, label="rule", color=COLORS["rule"])
    ax1.bar(x + w / 2, llm_t5, width=w, label="llm", color=COLORS["llm"])
    ax1.set_ylim(0, 115)
    ax1.set_ylabel("Failures found in top 5 (%)", fontsize=9.8, color="#1E293B")
    ax1.set_title("(a) Top-5 fault detection ratio", fontsize=11, fontweight="bold", color="#0F172A")
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=8.4)
    _style_ax(ax1)
    ax1.legend(frameon=False, fontsize=9, ncol=2)

    bars = ax2.bar(x, tokens, width=0.58, color=COLORS["tokens"])
    ax2.set_ylabel("Mean tokens per LLM call", fontsize=9.8, color="#1E293B")
    ax2.set_title("(b) Token usage per case (Groq free tier)", fontsize=11, fontweight="bold", color="#0F172A")
    ax2.set_xticks(x)
    ax2.set_xticklabels(labels, fontsize=8.4)
    _style_ax(ax2)
    for b, v in zip(bars, tokens):
        if v > 0:
            ax2.text(b.get_x() + b.get_width() / 2, v + 120, f"{int(v)}", ha="center", fontsize=6.4, color="#334155")

    fig.tight_layout()
    fig.savefig(out_path, dpi=300, facecolor="#FFFFFF")
    plt.close(fig)


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    data = json.loads((root / "benchmarks" / "results" / "original_rule_llm_summary.json").read_text(encoding="utf-8"))
    out_dir = root / "docs" / "figures"
    out_dir.mkdir(parents=True, exist_ok=True)
    cases = data["cases"]

    fig1_first_fail_rank(cases, out_dir / "fig1_first_fail_rank.png")
    fig2_apfd_comparison(cases, out_dir / "fig2_apfd_comparison.png")
    fig3_ttff_breakdown(cases, out_dir / "fig3_ttff_breakdown.png")
    fig4_top5_and_tokens(cases, out_dir / "fig4_top5_and_tokens.png")
    print(f"Generated 4 minimalist figures in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
