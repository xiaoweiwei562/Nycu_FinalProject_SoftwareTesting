"""Generate publication-quality 300-DPI evaluation charts from benchmark JSON."""

from __future__ import annotations

import json
from pathlib import Path
import statistics

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


# Configure Traditional Chinese font fallback on Windows/Linux.
plt.rcParams["font.sans-serif"] = [
    "Microsoft JhengHei",
    "PingFang TC",
    "Noto Sans CJK TC",
    "SimHei",
    "DejaVu Sans",
]
plt.rcParams["axes.unicode_minus"] = False

COLORS = {
    "original": "#94A3B8",
    "rule": "#2563EB",
    "llm": "#10B981",
}


def load_data(json_path: Path) -> dict:
    return json.loads(json_path.read_text(encoding="utf-8"))


def short_label(case_id: str) -> str:
    # tomlkit_01_cb9cb4c -> #01\ncb9cb4c
    parts = case_id.split("_")
    if len(parts) >= 3:
        return f"#{parts[1]}\n{parts[2]}"
    return case_id


def fig1_first_fail_rank(cases: list[dict], out_path: Path) -> None:
    labels = [short_label(c["case_id"]) for c in cases]
    orig = [c["strategies"]["original"]["summary"]["first_fail_rank"]["median"] for c in cases]
    rule = [c["strategies"]["rule"]["summary"]["first_fail_rank"]["median"] for c in cases]
    llm = [c["strategies"]["llm"]["summary"]["first_fail_rank"]["median"] for c in cases]

    x = np.arange(len(labels))
    w = 0.26

    fig, ax = plt.subplots(figsize=(11.5, 4.8), dpi=300)
    b1 = ax.bar(x - w, orig, width=w, label="Original（預設順序）", color=COLORS["original"])
    b2 = ax.bar(x, rule, width=w, label="Rule（覆蓋改動行數）", color=COLORS["rule"])
    b3 = ax.bar(x + w, llm, width=w, label="LLM（gpt-oss-120b 語意排序）", color=COLORS["llm"])

    ax.set_yscale("log")
    ax.set_ylim(0.7, 1500)
    ax.set_ylabel("首次失敗測試排名（對數刻度，越低越好）", fontsize=11, fontweight="bold")
    ax.set_title("圖 1：12 個 TOMLKit 歷史修正案例之首次失敗測試排名比較（3 輪中位數）", fontsize=13, fontweight="bold", pad=12)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9)
    ax.grid(axis="y", linestyle="--", alpha=0.45)
    ax.set_axisbelow(True)
    ax.legend(loc="upper right", frameon=True, fontsize=9.5)

    for bars in (b2, b3):
        for bar in bars:
            val = bar.get_height()
            if val <= 5 or val in (16, 32, 40, 128, 212):
                ax.text(
                    bar.get_x() + bar.get_width() / 2,
                    val * 1.12,
                    f"{int(val)}",
                    ha="center",
                    va="bottom",
                    fontsize=7,
                    color="#1E293B",
                    fontweight="bold",
                )

    # Highlight breakthrough cases & fallback case
    ax.annotate("LLM 突破\n128→1", xy=(0 + w, 1.35), xytext=(0 + w, 16),
                arrowprops=dict(arrowstyle="->", color="#059669", lw=1.2),
                fontsize=6.8, color="#065F46", fontweight="bold", ha="center",
                bbox=dict(boxstyle="round,pad=0.2", fc="#ECFDF5", ec="#10B981", lw=0.7))
    ax.annotate("LLM 突破\n212→2", xy=(1 + w, 2.4), xytext=(1 + w + 0.08, 28),
                arrowprops=dict(arrowstyle="->", color="#059669", lw=1.2),
                fontsize=6.8, color="#065F46", fontweight="bold", ha="center",
                bbox=dict(boxstyle="round,pad=0.2", fc="#ECFDF5", ec="#10B981", lw=0.7))
    ax.annotate("無候選\n安全退回", xy=(6, 540), xytext=(6, 980),
                fontsize=6.8, color="#9A3412", fontweight="bold", ha="center")

    fig.tight_layout()
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def fig2_apfd_comparison(cases: list[dict], out_path: Path) -> None:
    labels = [short_label(c["case_id"]) for c in cases] + ["平均\nMean", "中位數\nMedian"]
    orig = [c["strategies"]["original"]["summary"]["apfd"]["median"] for c in cases]
    rule = [c["strategies"]["rule"]["summary"]["apfd"]["median"] for c in cases]
    llm = [c["strategies"]["llm"]["summary"]["apfd"]["median"] for c in cases]

    orig_plot = orig + [statistics.mean(orig), statistics.median(orig)]
    rule_plot = rule + [statistics.mean(rule), statistics.median(rule)]
    llm_plot = llm + [statistics.mean(llm), statistics.median(llm)]

    x = np.arange(len(labels))
    w = 0.27

    fig, ax = plt.subplots(figsize=(12.0, 4.8), dpi=300)
    ax.bar(x - w, orig_plot, width=w, label="Original（預設順序）", color=COLORS["original"])
    ax.bar(x, rule_plot, width=w, label="Rule（覆蓋改動行數）", color=COLORS["rule"])
    ax.bar(x + w, llm_plot, width=w, label="LLM（gpt-oss-120b 語意排序）", color=COLORS["llm"])

    ax.axvline(x=11.5, color="#475569", linestyle=":", linewidth=1.3)
    ax.set_ylim(0, 1.13)
    ax.set_ylabel("APFD 分數（越高越好）", fontsize=11, fontweight="bold")
    ax.set_title("圖 2：各案例與整體之 APFD（Average Percentage of Faults Detected）比較", fontsize=13, fontweight="bold", pad=12)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.8)
    ax.grid(axis="y", linestyle="--", alpha=0.45)
    ax.set_axisbelow(True)
    ax.legend(loc="lower left", frameon=True, fontsize=9.5)

    for idx in (12, 13):
        ax.text(idx - w, orig_plot[idx] + 0.02, f"{orig_plot[idx]:.3f}", ha="center", fontsize=6.5, color="#475569")
        ax.text(idx, rule_plot[idx] + 0.02, f"{rule_plot[idx]:.3f}", ha="center", fontsize=6.5, color="#1D4ED8", fontweight="bold")
        ax.text(idx + w, llm_plot[idx] + 0.02, f"{llm_plot[idx]:.3f}", ha="center", fontsize=6.5, color="#047857", fontweight="bold")

    fig.tight_layout()
    fig.savefig(out_path, dpi=300)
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
        exec_part = max(0.0, total_med - api_med)
        llm_api.append(api_med)
        llm_exec.append(exec_part)

    x = np.arange(len(labels))
    w = 0.27

    fig, ax = plt.subplots(figsize=(11.5, 4.9), dpi=300)
    ax.bar(x - w, orig_ttff, width=w, label="Original TTFF", color=COLORS["original"])
    ax.bar(x, rule_ttff, width=w, label="Rule TTFF", color=COLORS["rule"])
    ax.bar(x + w, llm_exec, width=w, label="LLM：測試執行時間", color="#059669")
    ax.bar(x + w, llm_api, width=w, bottom=llm_exec, label="LLM：API 等待延遲（含重試）", color="#F59E0B")

    ax.set_ylabel("首次失敗總時間 TTFF（秒，越低越好）", fontsize=11, fontweight="bold")
    ax.set_title("圖 3：首次失敗總時間（TTFF）拆解：LLM API 延遲與實際測試執行時間", fontsize=13, fontweight="bold", pad=12)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9)
    ax.grid(axis="y", linestyle="--", alpha=0.45)
    ax.set_axisbelow(True)
    ax.legend(loc="upper left", frameon=True, fontsize=9.5)

    fig.tight_layout()
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def fig4_top5_and_tokens(cases: list[dict], out_path: Path) -> None:
    labels = [short_label(c["case_id"]) for c in cases]
    rule_t5 = [c["strategies"]["rule"]["summary"]["top5_fault_ratio"]["median"] * 100 for c in cases]
    llm_t5 = [c["strategies"]["llm"]["summary"]["top5_fault_ratio"]["median"] * 100 for c in cases]
    tokens = [
        sum(m.get("prompt_tokens", 0) + m.get("completion_tokens", 0) for m in c["strategies"]["llm"]["meta"]) / 3.0
        for c in cases
    ]

    x = np.arange(len(labels))
    w = 0.35

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.5), dpi=300)

    ax1.bar(x - w / 2, rule_t5, width=w, label="Rule", color=COLORS["rule"])
    ax1.bar(x + w / 2, llm_t5, width=w, label="LLM", color=COLORS["llm"])
    ax1.set_ylim(0, 115)
    ax1.set_ylabel("Top-5 失敗偵測比例（%）", fontsize=10.5, fontweight="bold")
    ax1.set_title("(a) 前 5 個測試找到的失敗比例", fontsize=11.5, fontweight="bold")
    ax1.set_xticks(x)
    ax1.set_xticklabels([f"#{c['case_id'].split('_')[1]}" for c in cases], fontsize=8.5)
    ax1.grid(axis="y", linestyle="--", alpha=0.45)
    ax1.set_axisbelow(True)
    ax1.legend(fontsize=9)

    bars = ax2.bar(x, tokens, width=0.62, color="#6366F1")
    ax2.set_ylabel("平均單次呼叫 Token 數", fontsize=10.5, fontweight="bold")
    ax2.set_title("(b) LLM 單次排序平均 Token 用量（Groq 免費額度）", fontsize=11.5, fontweight="bold")
    ax2.set_xticks(x)
    ax2.set_xticklabels([f"#{c['case_id'].split('_')[1]}" for c in cases], fontsize=8.5)
    ax2.grid(axis="y", linestyle="--", alpha=0.45)
    ax2.set_axisbelow(True)
    for b, v in zip(bars, tokens):
        if v > 0:
            ax2.text(b.get_x() + b.get_width() / 2, v + 120, f"{int(v)}", ha="center", fontsize=6.5, color="#312E81")

    fig.suptitle("圖 4：Top-5 錯誤偵測率與 LLM Token 消耗分析", fontsize=13, fontweight="bold", y=1.02)
    fig.tight_layout()
    fig.savefig(out_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    data = load_data(root / "benchmarks" / "results" / "original_rule_llm_summary.json")
    out_dir = root / "docs" / "figures"
    out_dir.mkdir(parents=True, exist_ok=True)
    cases = data["cases"]

    fig1_first_fail_rank(cases, out_dir / "fig1_first_fail_rank.png")
    fig2_apfd_comparison(cases, out_dir / "fig2_apfd_comparison.png")
    fig3_ttff_breakdown(cases, out_dir / "fig3_ttff_breakdown.png")
    fig4_top5_and_tokens(cases, out_dir / "fig4_top5_and_tokens.png")
    print(f"Generated 4 figures in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
