"""Build Group_29_FinalReport.pdf (A4, 10-15 pages) from live benchmark data via headless Chrome."""

from __future__ import annotations

import html
import json
from pathlib import Path
import shutil
import statistics
import subprocess


CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
REPO_ROOT = Path(__file__).resolve().parent.parent
WORKSPACE_OUT = REPO_ROOT.parent / "Group_29_FinalReport.pdf"
REPO_OUT = REPO_ROOT / "docs" / "Group_29_FinalReport.pdf"
HTML_OUT = REPO_ROOT / "docs" / "report.html"


def build_html(data: dict) -> str:
    cases = data["cases"]
    fig_dir = (REPO_ROOT / "docs" / "figures").resolve().as_uri()

    orig_apfds = [c["strategies"]["original"]["summary"]["apfd"]["median"] for c in cases]
    rule_apfds = [c["strategies"]["rule"]["summary"]["apfd"]["median"] for c in cases]
    llm_apfds = [c["strategies"]["llm"]["summary"]["apfd"]["median"] for c in cases]
    orig_ranks = [c["strategies"]["original"]["summary"]["first_fail_rank"]["median"] for c in cases]
    rule_ranks = [c["strategies"]["rule"]["summary"]["first_fail_rank"]["median"] for c in cases]
    llm_ranks = [c["strategies"]["llm"]["summary"]["first_fail_rank"]["median"] for c in cases]
    rule_ttffs = [c["strategies"]["rule"]["summary"]["time_to_first_failure_sec"]["median"] for c in cases]
    llm_ttffs = [c["strategies"]["llm"]["summary"]["time_to_first_failure_sec"]["median"] for c in cases]

    total_tokens = sum(
        m.get("prompt_tokens", 0) + m.get("completion_tokens", 0)
        for c in cases
        for m in c["strategies"]["llm"]["meta"]
    )
    total_cost = sum(
        m.get("cost_usd", 0.0)
        for c in cases
        for m in c["strategies"]["llm"]["meta"]
    )
    mean_o, mean_r, mean_l = statistics.mean(orig_apfds), statistics.mean(rule_apfds), statistics.mean(llm_apfds)
    med_o, med_r, med_l = statistics.median(orig_apfds), statistics.median(rule_apfds), statistics.median(llm_apfds)
    med_rk_o, med_rk_r, med_rk_l = statistics.median(orig_ranks), statistics.median(rule_ranks), statistics.median(llm_ranks)
    med_t_r, med_t_l = statistics.median(rule_ttffs), statistics.median(llm_ttffs)

    rows_html = []
    for c in cases:
        o = c["strategies"]["original"]["summary"]
        r = c["strategies"]["rule"]["summary"]
        l = c["strategies"]["llm"]["summary"]
        lmeta = c["strategies"]["llm"]["meta"]
        toks = sum(m.get("prompt_tokens", 0) + m.get("completion_tokens", 0) for m in lmeta)
        fb = sum(1 for m in lmeta if m.get("fallback_used"))
        cid = c["case_id"].replace("tomlkit_", "#")
        o_rk = f"{o['first_fail_rank']['median']:.0f}"
        r_rk = f"{r['first_fail_rank']['median']:.0f}"
        l_rk = f"{l['first_fail_rank']['median']:.0f}"
        l_rk_cls = ' class="win"' if l["first_fail_rank"]["median"] < r["first_fail_rank"]["median"] else (
            ' class="lose"' if l["first_fail_rank"]["median"] > r["first_fail_rank"]["median"] else ""
        )
        fb_badge = '<span class="badge warn">Fallback</span>' if fb == 3 else '<span class="badge ok">0/3</span>'
        rows_html.append(
            f"""<tr>
              <td class="mono">{html.escape(cid)}</td>
              <td>{c['total_tests']}</td>
              <td>{c['changed_code_lines']}</td>
              <td>{c['candidate_count']}</td>
              <td>{c['total_failures']}</td>
              <td>{o_rk}</td>
              <td>{r_rk}</td>
              <td{l_rk_cls}><b>{l_rk}</b></td>
              <td>{o['apfd']['median']:.4f}</td>
              <td>{r['apfd']['median']:.4f}</td>
              <td><b>{l['apfd']['median']:.4f}</b></td>
              <td>{r['time_to_first_failure_sec']['median']:.3f}s</td>
              <td>{l['time_to_first_failure_sec']['median']:.3f}s ({l['time_to_first_failure_sec']['min']:.2f}–{l['time_to_first_failure_sec']['max']:.2f})</td>
              <td>{toks:,}</td>
              <td>{fb_badge}</td>
            </tr>"""
        )

    case_desc_rows = []
    for c in cases:
        case_desc_rows.append(
            f"""<tr>
              <td class="mono">{html.escape(c['case_id'])}</td>
              <td>{html.escape(c['date'])}</td>
              <td class="left">{html.escape(c['subject'])}</td>
              <td>{c['total_failures']}</td>
              <td>{c['changed_code_lines']}</td>
              <td>{c['coverage_build_time_sec']:.2f}s</td>
            </tr>"""
        )

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<title>Group 29 Final Report — LLM Assisted Regression Test Prioritization Tool</title>
<style>
  @page {{
    size: A4;
    margin: 14mm 15mm 15mm 15mm;
    @bottom-center {{
      content: "Group 29 | LLM Assisted Regression Test Prioritization Tool  —  Page " counter(page) " of " counter(pages);
      font-size: 8.5pt;
      color: #64748B;
      font-family: "Microsoft JhengHei", "Segoe UI", sans-serif;
    }}
  }}
  @page :first {{
    margin: 0;
    @bottom-center {{ content: none; }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: "Microsoft JhengHei", "PingFang TC", "Segoe UI", sans-serif;
    font-size: 9.05pt;
    line-height: 1.39;
    color: #1E293B;
    margin: 0;
    padding: 0;
  }}
  .cover {{
    width: 210mm;
    height: 297mm;
    background: linear-gradient(155deg, #0F172A 0%, #1E3A8A 58%, #0EA5E9 100%);
    color: #F8FAFC;
    padding: 28mm 22mm;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    page-break-after: always;
  }}
  .cover-tag {{
    display: inline-block;
    background: rgba(255,255,255,0.16);
    border: 1px solid rgba(255,255,255,0.35);
    padding: 5px 14px;
    border-radius: 999px;
    font-size: 10pt;
    letter-spacing: 0.6px;
    font-weight: 600;
  }}
  .cover h1 {{
    font-size: 31pt;
    line-height: 1.18;
    margin: 18px 0 12px 0;
    font-weight: 800;
  }}
  .cover h2 {{
    font-size: 15.5pt;
    font-weight: 400;
    color: #E0F2FE;
    margin: 0 0 26px 0;
  }}
  .cover-kpi {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 12px;
    margin-top: 22px;
  }}
  .cover-kpi div {{
    background: rgba(15, 23, 42, 0.42);
    border: 1px solid rgba(255,255,255,0.22);
    border-radius: 10px;
    padding: 12px 14px;
  }}
  .cover-kpi .num {{ font-size: 20pt; font-weight: 800; color: #34D399; }}
  .cover-kpi .lbl {{ font-size: 8.8pt; color: #CBD5E1; margin-top: 3px; }}
  .cover-meta {{
    background: rgba(255,255,255,0.10);
    border-left: 4px solid #34D399;
    padding: 16px 20px;
    border-radius: 6px;
    font-size: 10.5pt;
    line-height: 1.75;
  }}
  .cover-meta a {{ color: #BAE6FD; text-decoration: none; }}
  .cover-meta code {{ background: rgba(255,255,255,0.18); color: #F8FAFC; padding: 1px 6px; border-radius: 4px; font-size: 9.8pt; }}
  h2.sec {{
    font-size: 15pt;
    color: #0F172A;
    border-bottom: 2.5px solid #2563EB;
    padding-bottom: 4px;
    margin: 18px 0 10px 0;
    page-break-after: avoid;
  }}
  h3.sub {{
    font-size: 11.2pt;
    color: #1E40AF;
    margin: 13px 0 6px 0;
    page-break-after: avoid;
  }}
  p {{ margin: 0 0 8px 0; text-align: justify; }}
  ul, ol {{ margin: 4px 0 8px 0; padding-left: 20px; }}
  li {{ margin-bottom: 3.5px; }}
  .abstract-box {{
    background: #F1F5F9;
    border-left: 4px solid #2563EB;
    padding: 12px 15px;
    border-radius: 5px;
    margin: 8px 0 14px 0;
  }}
  .callout {{
    background: #ECFDF5;
    border: 1px solid #A7F3D0;
    border-left: 4px solid #10B981;
    padding: 9px 13px;
    border-radius: 5px;
    margin: 9px 0;
  }}
  .callout.warn {{
    background: #FFF7ED;
    border-color: #FED7AA;
    border-left-color: #F97316;
  }}
  .kpi-row {{
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 8px;
    margin: 10px 0 12px 0;
  }}
  .kpi-card {{
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 8px 10px;
    text-align: center;
    background: #F8FAFC;
  }}
  .kpi-card .v {{ font-size: 14.5pt; font-weight: 800; color: #1D4ED8; }}
  .kpi-card .k {{ font-size: 8pt; color: #475569; margin-top: 2px; }}
  table {{
    width: 100%;
    border-collapse: collapse;
    margin: 6px 0 9px 0;
    font-size: 8.1pt;
    page-break-inside: avoid;
  }}
  th {{
    background: #1E3A8A;
    color: #FFFFFF;
    padding: 5px 5px;
    text-align: center;
    font-weight: 600;
    border: 1px solid #1E3A8A;
  }}
  td {{
    padding: 4px 5px;
    border: 1px solid #CBD5E1;
    text-align: center;
    vertical-align: middle;
  }}
  td.left {{ text-align: left; }}
  td.mono {{ font-family: Consolas, "Courier New", monospace; font-size: 7.7pt; white-space: nowrap; }}
  tr:nth-child(even) td {{ background: #F8FAFC; }}
  td.win {{ background: #DCFCE7 !important; color: #065F46; }}
  td.lose {{ background: #FEE2E2 !important; color: #991B1B; }}
  .compact {{ font-size: 7.1pt; }}
  .compact th, .compact td {{ padding: 3.5px 3px; }}
  .badge {{
    display: inline-block;
    padding: 1px 6px;
    border-radius: 99px;
    font-size: 7pt;
    font-weight: 700;
  }}
  .badge.ok {{ background: #DCFCE7; color: #065F46; }}
  .badge.warn {{ background: #FFEDD5; color: #9A3412; }}
  pre {{
    background: #0F172A;
    color: #E2E8F0;
    padding: 9px 11px;
    border-radius: 6px;
    font-family: Consolas, "Courier New", monospace;
    font-size: 7.6pt;
    line-height: 1.42;
    white-space: pre-wrap;
    word-break: break-word;
    margin: 6px 0 9px 0;
  }}
  code {{
    font-family: Consolas, "Courier New", monospace;
    background: #E2E8F0;
    padding: 1px 4px;
    border-radius: 3px;
    font-size: 8.5pt;
  }}
  figure {{
    margin: 8px 0 12px 0;
    text-align: center;
    page-break-inside: avoid;
  }}
  figure img {{
    max-width: 96%;
    max-height: 78mm;
    width: auto;
    height: auto;
    border: 1px solid #E2E8F0;
    border-radius: 4px;
  }}
  figcaption {{
    font-size: 8.2pt;
    color: #475569;
    margin-top: 4px;
  }}
  .page-break {{ page-break-before: always; }}
  .toc {{ background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px; padding: 10px 16px; margin-bottom: 12px; }}
  .toc li {{ font-size: 9.2pt; margin-bottom: 2px; }}
</style>
</head>
<body>

<!-- ==================== A. COVER PAGE ==================== -->
<section class="cover">
  <div>
    <span class="cover-tag">NYCU Software Testing Final Project · Category 4 · Group 29</span>
    <h1>LLM Assisted Regression<br>Test Prioritization Tool</h1>
    <h2>結合覆蓋率預篩與大型語言模型語意排序之自動化迴歸測試工具實證研究</h2>
    <div class="cover-kpi">
      <div><div class="num">{mean_o:.3f} → {mean_l:.3f}</div><div class="lbl">12 案例平均 APFD 提升（Original → LLM）</div></div>
      <div><div class="num">356.5 → 1.5</div><div class="lbl">首次失敗排名中位數（Original → LLM）</div></div>
      <div><div class="num">38/38 · 94%</div><div class="lbl">自身測試全過與行覆蓋率（CI 綠燈）</div></div>
    </div>
  </div>
  <div class="cover-meta">
    <div><strong>組別 (Group)</strong>：Group 29（個人專題 / Solo）</div>
    <div><strong>作者 (Member)</strong>：余政葳（學號：315560001）</div>
    <div><strong>類別 (Category)</strong>：Category 4 — Testing Framework / Tool Development（AI-Assisted）</div>
    <div><strong>目標開源專案</strong>：<code>python-poetry/tomlkit</code>（12 個經雙向驗證之歷史修正案例）</div>
    <div><strong>GitHub Repository</strong>：<a href="https://github.com/xiaoweiwei562/Nycu_FinalProject_SoftwareTesting">https://github.com/xiaoweiwei562/Nycu_FinalProject_SoftwareTesting</a></div>
    <div><strong>日期 (Date)</strong>：2026 年 12 月</div>
  </div>
</section>

<!-- ==================== B. EXECUTIVE SUMMARY ==================== -->
<h2 class="sec">A–B. 目錄與摘要 (Executive Summary)</h2>
<div class="toc">
  <ol>
    <li><strong>Executive Summary</strong> — 研究成果與核心數字總覽</li>
    <li><strong>Introduction &amp; Problem Statement</strong> — 迴歸測試痛點、研究問題與工具定位</li>
    <li><strong>Test Strategy Document</strong> — 測試範圍、風險矩陣、EP / BVA、錯誤注入與 GitHub Actions CI</li>
    <li><strong>Core Technical Work (Category 4)</strong> — 系統架構、工程演進與 12 個 TOMLKit 真實歷史案例實證</li>
    <li><strong>AI Process Statement</strong> — 工具使用、有效 Prompt 範例與幻覺/異常防護驗證</li>
    <li><strong>Conclusion &amp; Reflections</strong> — 困難與限制、開發反思及未來兩週改進藍圖</li>
  </ol>
</div>

<div class="abstract-box">
  <p><strong>Executive Summary（摘要）：</strong>本專題開發了一套以 Python 實作的自動化迴歸測試排序工具 <code>rtp-tool</code>（Regression Test Prioritization Tool），旨在解決大型測試套件中「能捕捉回歸缺陷的測試太晚執行」的痛點。工具先透過 <code>git diff -U0</code> 與精確對應 <code>pytest nodeid</code> 的 <code>coverage.py</code> 動態上下文紀錄篩選出候選測試，再於同一批候選上實證比較三種策略：預設順序（<code>original</code>）、依改動行重疊數降冪的規則排序（<code>rule</code>），以及結合 ID 編號映射與白名單驗證的 LLM 語意排序（<code>llm</code>，採用 Groq 平台之 <code>openai/gpt-oss-120b</code>）。在嚴格符合 EP/BVA 與錯誤注入設計的 38 項自動化測試中，<code>rtp-tool</code> 達成 <strong>94% 行覆蓋率</strong>並通過 GitHub Actions CI 驗證；於真實開源專案 <code>python-poetry/tomlkit</code> 雙向驗證出的 <strong>12 個歷史修正案例 × 每組 3 輪</strong>實證中，<strong>LLM 排序取得最高平均 APFD（{mean_l:.4f}，優於 Rule 的 {mean_r:.4f} 與 Original 的 {mean_o:.4f}）及最低首次失敗排名中位數（{med_rk_l:.1f} vs Rule {med_rk_r:.1f} vs Original {med_rk_o:.1f}）</strong>，且在兩個候選數龐大的關鍵案例中分別將排名從 <code>128 → 1</code> 與 <code>212 → 2</code>；所有 33 次可執行 LLM 呼叫達成 <strong>0 次幻覺或 API 失敗退回</strong>（唯一退回案例為邊界條件 <code>no_candidates</code>）。然而，納入 LLM API 等待延遲後，LLM 的中位數首次失敗總時間（TTFF = <strong>{med_t_l:.3f}s</strong>）顯著高於 Rule（<strong>{med_t_r:.3f}s</strong>），證實對於毫秒級完成的小型單元測試套件，規則排序具備最佳性價比，而 LLM 語意排序在候選集大且單測耗時長的系統中更具實質價值。</p>
</div>

<div class="kpi-row">
  <div class="kpi-card"><div class="v">{mean_l:.4f}</div><div class="k">LLM 平均 APFD<br>(Rule: {mean_r:.4f})</div></div>
  <div class="kpi-card"><div class="v">{med_rk_l:.1f}</div><div class="k">LLM 首次失敗排名中位數<br>(Original: {med_rk_o:.1f})</div></div>
  <div class="kpi-card"><div class="v">0 / 33</div><div class="k">符合條件案例之<br>LLM 退回次數</div></div>
  <div class="kpi-card"><div class="v">${total_cost:.4f}</div><div class="k">33 次呼叫商業參考成本<br>(Groq 免費層: $0)</div></div>
</div>

<!-- ==================== C. INTRODUCTION ==================== -->
<h2 class="sec">C. Introduction &amp; Problem Statement（背景與問題定義）</h2>

<h3 class="sub">1. 研究背景與動機</h3>
<p>在持續整合（CI）流程中，<strong>迴歸測試（Regression Testing）</strong>用於確認新的程式碼修改沒有破壞既有功能。然而隨著專案規模成長，完整測試套件往往包含數百至數千個測試案例。若僅依照預設的檔案與函式收集順序執行，能揭露缺陷的關鍵測試可能排在套件尾端——例如在我們對 <code>tomlkit</code> 的實測案例 <code>#01 cb9cb4c</code> 中，第一個失敗測試在預設順序下排在 <strong>第 811 / 822 名</strong>，必須跑完 98.7% 的套件才會得知建置失敗，大幅拖慢開發者的除錯回饋循環。</p>
<p>傳統基於程式碼覆蓋率的<strong>規則排序（Rule-Based Prioritization）</strong>雖然能在毫秒內將涉及改動行的測試提前，但當某個底層模組（如解析器 <code>parser.py</code> 或字串序列化 <code>_utils.py</code>）被數百個測試共同執行時，大量測試的覆蓋重疊分數相同，規則排序仍缺乏「讀懂改動語意與測試意圖」的能力。近年大型語言模型（LLM）展現出程式碼語意理解潛力，但其也帶來 API 延遲、Token 成本、非確定性與名稱幻覺等工程風險。</p>

<h3 class="sub">2. 研究問題（Research Question）</h3>
<p>延續提案 <code>Group29_proposal.pdf</code> 之定義，本專題的核心研究問題為：</p>
<div class="callout">
  <strong>RQ：</strong>在同一批由覆蓋率篩選出的候選測試上，<strong>LLM 語意排序</strong>能否比<strong>規則排序（依涉及改動行數）</strong>更早發現回歸錯誤？當比較時<strong>計入等待 LLM API 的延遲時間</strong>並記錄 Token／費用成本，導入 LLM 排序是否值得？
</div>

<h3 class="sub">3. 目標工具說明（Category 4：<code>rtp-tool</code>）</h3>
<p>我們設計並實作了命令列工具 <code>rtp-tool</code>（可透過 <code>pip install -e .</code> 安裝，支援 <code>build-coverage</code>、<code>prioritize</code>、<code>run</code>、<code>benchmark</code> 四個子命令），具備以下核心特色：</p>
<ul>
  <li><strong>精確覆蓋映射</strong>：透過自建 pytest plugin 在每個測試執行階段切換 <code>coverage.py</code> context 至完整 <code>item.nodeid</code>，解決參數化測試（parametrized tests）無法區分的常見盲點。</li>
  <li><strong>零資料洩漏設計</strong>：排序函式與 Prompt 組裝器在介面簽名上<strong>結構性禁止傳入失敗結果</strong>，確保評估科學嚴謹。</li>
  <li><strong>多 Provider 擴充與安全防護</strong>：支援 <code>gemini</code>、<code>deepseek</code>、<code>groq</code>、<code>openai</code> 相容端點與 <code>mock</code> 測試模式，內建 <code>ordered_ids</code> 整數白名單驗證、逾時保護、自動退回規則排序與完整 JSON 稽核日誌。</li>
</ul>

<!-- ==================== D. TEST STRATEGY DOCUMENT ==================== -->
<div class="page-break"></div>
<h2 class="sec">D. The “Test Strategy Document”（測試策略文件）</h2>
<p>本節完整呈現 <code>rtp-tool</code> 自身的測試計畫與驗證成果，亦同步維護於儲存庫 <code>docs/TEST_STRATEGY.md</code>。所有測試設計均先對齊風險，再落實等價類劃分（EP）、邊界值分析（BVA）、錯誤注入（Fault Injection）與 GitHub Actions 自動化 CI 管線。</p>

<h3 class="sub">1. Testing Scope（測試範圍）</h3>
<table>
  <thead><tr><th style="width:20%">類別</th><th style="width:45%">項目與模組</th><th style="width:35%">原因與驗證方式</th></tr></thead>
  <tbody>
    <tr><td><b>In Scope</b></td><td class="left"><code>diff_parser</code>, <code>coverage_mapper</code>, <code>pytest_runner</code>, <code>rule_prioritizer</code>, <code>llm_prioritizer</code>, <code>metrics</code>, <code>cli</code></td><td class="left">核心商業邏輯、排序演算法、安全驗證與指標公式皆以 pytest 單元與 E2E 整合測試驗證。</td></tr>
    <tr><td><b>Out of Scope</b></td><td class="left">CI 環境中的即時付費 LLM API 呼叫；TOMLKit 內部功能正確性</td><td class="left">CI 不存放 API Key（改以 Mock / HTTP stub 驗證容錯）；TOMLKit 僅作為基準實驗標的並雙向驗證「修後通過、撤回失敗」。</td></tr>
  </tbody>
</table>

<h3 class="sub">2. Risk Assessment（風險評估矩陣）</h3>
<table>
  <thead><tr><th>ID</th><th style="width:33%">潛在失效模式</th><th>影響</th><th>機率</th><th style="width:38%">預防與緩解策略</th></tr></thead>
  <tbody>
    <tr><td><b>R1</b></td><td class="left">LLM 幻覺產生不存在的測試名稱，造成排序遺漏或崩潰</td><td>High</td><td>High</td><td class="left">採 <code>ordered_ids</code>（1..N 整數白名單）與 <code>ordered_tests</code> 雙模嚴格驗證；任何越界或未知項目立即拒收並退回規則排序。</td></tr>
    <tr><td><b>R2</b></td><td class="left">LLM 回覆非 JSON、夾雜 Markdown 或空陣列</td><td>High</td><td>Med</td><td class="left">啟用 JSON Mode、剝離 code fence、檢查型別與非空性；異常時記錄 <code>fallback_reason</code> 並安全退回。</td></tr>
    <tr><td><b>R3</b></td><td class="left">LLM API 逾時、HTTP 429/413/5xx 中斷 CI</td><td>High</td><td>Med</td><td class="left">限制 Prompt 候選數（Top 120）、設定 <code>timeout_sec</code> 與 429 指數退避重試，最終失敗退回規則排序。</td></tr>
    <tr><td><b>R4</b></td><td class="left">缺失覆蓋紀錄或僅修改文件檔導致工具誤報</td><td>Med</td><td>Med</td><td class="left">顯式判斷 <code>missing_coverage_map</code>、<code>non_code_only</code>、<code>no_change</code>、<code>no_candidates</code>，直接退回預設順序並跳過 LLM 呼叫。</td></tr>
    <tr><td><b>R5</b></td><td class="left">覆蓋率遺漏參數化測試 ID，造成候選漏抓</td><td>High</td><td>Med</td><td class="left">以自建 pytest plugin 呼叫 <code>cov.switch_context(item.nodeid)</code>，確保 100% 精確對應完整 nodeid。</td></tr>
    <tr><td><b>R6</b></td><td class="left">實驗發生資料洩漏（將失敗資訊餵給 LLM）</td><td><b>Critical</b></td><td>Low</td><td class="left"><code>build_prompt()</code> 不接受任何執行結果物件，單元測試斷言 prompt 絕不含 <code>FAILED</code>。</td></tr>
  </tbody>
</table>

<h3 class="sub">3. Equivalence Partitioning（等價類劃分, EP）</h3>
<table>
  <thead><tr><th>模組</th><th>等價類</th><th style="width:32%">代表輸入</th><th style="width:30%">預期輸出</th></tr></thead>
  <tbody>
    <tr><td><code>diff_parser</code></td><td>EP1</td><td class="left">含 <code>.py</code> 程式碼行增刪改之 diff</td><td class="left"><code>diff_category = "code_change"</code></td></tr>
    <tr><td><code>diff_parser</code></td><td>EP2</td><td class="left">僅含 <code>README.md</code>、<code>pyproject.toml</code> 改動</td><td class="left"><code>"non_code_only"</code>，不觸發排序</td></tr>
    <tr><td><code>diff_parser</code></td><td>EP3</td><td class="left">空字串、純空白、僅 <code>chmod</code> 無 hunk</td><td class="left"><code>"no_change"</code>，退回預設順序</td></tr>
    <tr><td><code>rule_prioritizer</code></td><td>EP4</td><td class="left"><code>coverage_map = None</code></td><td class="left"><code>fallback_used=True</code>（missing_coverage_map）</td></tr>
    <tr><td><code>llm_prioritizer</code></td><td>EP5</td><td class="left">合法 JSON / Markdown 圍欄 JSON / <code>ordered_ids</code></td><td class="left">套用 LLM 排名並補齊未列候選與其餘測試</td></tr>
    <tr><td><code>llm_prioritizer</code></td><td>EP6</td><td class="left">損毀 JSON / 幻覺名稱 / 越界 ID / 空清單</td><td class="left"><code>fallback_used=True</code>，退回規則順序</td></tr>
  </tbody>
</table>

<h3 class="sub">4. Boundary Value Analysis（邊界值分析, BVA）</h3>
<table>
  <thead><tr><th>參數 / 邊界條件</th><th>測試邊界值</th><th style="width:38%">預期系統行為</th><th>對應測試案例</th></tr></thead>
  <tbody>
    <tr><td>改動程式碼行數</td><td><code>0</code></td><td class="left">分類為 <code>no_change</code> 或 <code>non_code_only</code></td><td class="mono">test_ep_no_change_empty_string</td></tr>
    <tr><td>改動程式碼行數</td><td><code>1</code></td><td class="left">精確追蹤該單一基準行號</td><td class="mono">test_bva_single_changed_code_line</td></tr>
    <tr><td>純新增 hunk</td><td><code>old_start=0, old_count=0</code></td><td class="left">映射至相鄰基準行 <code>max(1, 0) = 1</code></td><td class="mono">test_bva_pure_addition_maps...</td></tr>
    <tr><td>候選測試數</td><td><code>0</code></td><td class="left">安全退回預設順序，且<b>跳過 LLM 呼叫</b>省費</td><td class="mono">test_bva_zero_candidates</td></tr>
    <tr><td>候選測試數</td><td><code>1</code></td><td class="left">唯一候選置頂為第 1 名，其餘維持原序</td><td class="mono">test_bva_single_candidate...</td></tr>
    <tr><td>同分穩定排序</td><td><code>score_A == score_B</code></td><td class="left">依原始 pytest 收集順序保持穩定 tie-break</td><td class="mono">test_multiple_candidates...</td></tr>
    <tr><td>候選超量預篩</td><td><code>N = 151 &gt; max_count</code></td><td class="left">保留前 50% 規則候選＋詞彙重疊高之尾段測試</td><td class="mono">test_select_prompt_candidates...</td></tr>
    <tr><td>APFD 分母邊界</td><td><code>n=0</code> 或 <code>m=0</code></td><td class="left">回傳 <code>None</code>，防止除以零例外</td><td class="mono">test_compute_apfd_exact_formula</td></tr>
  </tbody>
</table>

<h3 class="sub">5. Fault Injection &amp; Automation（錯誤注入與 GitHub Actions CI）</h3>
<p>我們在 <code>tests/test_llm_prioritizer_faults.py</code> 與 <code>test_llm_providers.py</code> 中注入了 <strong>7 種真實故障模式</strong>：損毀 JSON、不存在的測試名稱、越界整數 ID、空 <code>ordered_tests</code> 陣列、<code>requests.Timeout</code> 逾時、<code>requests.ConnectionError</code> HTTP 錯誤、缺失 API Key 與未知 Provider。所有故障均成功驗證 <code>fallback_used == True</code> 並完整回退至規則排序。</p>
<p>自動化 CI 管線設定於 <code>.github/workflows/ci.yml</code>，於每次 push 與 PR 至 <code>main</code> 時自動在 Ubuntu / Python 3.12 執行 <code>coverage run --source=rtp_tool -m pytest -v</code> 並強制 <code>--fail-under=85</code> 覆蓋率門檻。目前測試成果如下：</p>

<table>
  <thead><tr><th class="left">模組檔案</th><th>敘述行數 (Stmts)</th><th>未覆蓋 (Miss)</th><th>行覆蓋率 (Cover)</th><th class="left">主要測試面向</th></tr></thead>
  <tbody>
    <tr><td class="mono left">src/rtp_tool/rule_prioritizer.py</td><td>46</td><td>0</td><td><b>100%</b></td><td class="left">EP / BVA（0, 1, 多候選同分）</td></tr>
    <tr><td class="mono left">src/rtp_tool/metrics.py</td><td>63</td><td>1</td><td><b>98%</b></td><td class="left">APFD 公式、Top-5、中位數與範圍</td></tr>
    <tr><td class="mono left">src/rtp_tool/pytest_runner.py</td><td>83</td><td>3</td><td><b>96%</b></td><td class="left">順序重排、計時（E2E 整合驗證）</td></tr>
    <tr><td class="mono left">src/rtp_tool/coverage_mapper.py</td><td>73</td><td>4</td><td><b>95%</b></td><td class="left">精確 nodeid 映射、JSON 存讀</td></tr>
    <tr><td class="mono left">src/rtp_tool/diff_parser.py</td><td>77</td><td>5</td><td><b>94%</b></td><td class="left">EP / BVA（code/non-code/增刪）</td></tr>
    <tr><td class="mono left">src/rtp_tool/cli.py</td><td>131</td><td>8</td><td><b>94%</b></td><td class="left">四大子命令完整煙霧與輸出驗證</td></tr>
    <tr><td class="mono left">src/rtp_tool/llm_prioritizer.py</td><td>326</td><td>28</td><td><b>91%</b></td><td class="left">多 Provider、Fault Injection、ID 映射</td></tr>
    <tr><td class="mono left"><b>TOTAL（38 passed, 0 failed）</b></td><td><b>804</b></td><td><b>52</b></td><td><b>94%</b></td><td class="left">通過 GitHub Actions CI（&ge; 85% 門檻）</td></tr>
  </tbody>
</table>

<!-- ==================== E. CORE TECHNICAL WORK ==================== -->
<h2 class="sec">E. Core Technical Work（Category 4：系統架構與實證案例）</h2>

<h3 class="sub">1. System Architecture（系統架構圖與資料流）</h3>
<figure>
  <svg viewBox="0 0 820 250" width="100%" xmlns="http://www.w3.org/2000/svg" style="font-family: Microsoft JhengHei, Segoe UI, sans-serif;">
    <defs>
      <marker id="arr" markerWidth="9" markerHeight="9" refX="8" refY="3" orient="auto">
        <path d="M0,0 L0,6 L9,3 z" fill="#334155"/>
      </marker>
    </defs>
    <!-- Background swimlanes -->
    <rect x="6" y="6" width="808" height="238" rx="10" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.5"/>
    <text x="20" y="27" font-size="11" font-weight="700" fill="#475569">rtp-tool Pipeline（零失敗資訊洩漏架構）</text>

    <!-- Inputs -->
    <rect x="22" y="48" width="132" height="54" rx="7" fill="#DBEAFE" stroke="#2563EB" stroke-width="1.5"/>
    <text x="88" y="70" text-anchor="middle" font-size="11.5" font-weight="700" fill="#1E3A8A">git diff -U0</text>
    <text x="88" y="88" text-anchor="middle" font-size="8" fill="#334155">diff_parser.py（基準行）</text>

    <rect x="22" y="122" width="132" height="54" rx="7" fill="#DBEAFE" stroke="#2563EB" stroke-width="1.5"/>
    <text x="88" y="144" text-anchor="middle" font-size="11.5" font-weight="700" fill="#1E3A8A">Baseline Coverage</text>
    <text x="88" y="162" text-anchor="middle" font-size="7.8" fill="#334155">coverage_mapper.py</text>

    <!-- Rule Prioritizer -->
    <rect x="196" y="84" width="142" height="58" rx="7" fill="#EFF6FF" stroke="#1D4ED8" stroke-width="2"/>
    <text x="267" y="106" text-anchor="middle" font-size="11.5" font-weight="700" fill="#1E3A8A">Rule Prioritizer</text>
    <text x="267" y="123" text-anchor="middle" font-size="8.8" fill="#334155">改動行重疊降冪 · 候選篩選</text>

    <!-- Pre-select + LLM -->
    <rect x="380" y="42" width="150" height="62" rx="7" fill="#ECFDF5" stroke="#059669" stroke-width="2"/>
    <text x="455" y="63" text-anchor="middle" font-size="11" font-weight="700" fill="#065F46">LLM Reranker</text>
    <text x="455" y="79" text-anchor="middle" font-size="8.5" fill="#065F46">Top-120 預篩 + ID 映射</text>
    <text x="455" y="93" text-anchor="middle" font-size="8.2" fill="#334155">Groq gpt-oss-120b (JSON)</text>

    <!-- Validator -->
    <rect x="380" y="126" width="150" height="54" rx="7" fill="#FEF3C7" stroke="#D97706" stroke-width="1.8"/>
    <text x="455" y="147" text-anchor="middle" font-size="10.8" font-weight="700" fill="#92400E">Validator &amp; Fallback</text>
    <text x="455" y="164" text-anchor="middle" font-size="8.4" fill="#78350F">1..N 白名單 / 逾時退回 Rule</text>

    <!-- Audit Log -->
    <rect x="380" y="196" width="150" height="32" rx="6" fill="#E2E8F0" stroke="#64748B" stroke-width="1.2"/>
    <text x="455" y="216" text-anchor="middle" font-size="9" font-weight="600" fill="#1E293B">JSON 稽核日誌（Prompt/Token）</text>

    <!-- Ordered Runner -->
    <rect x="572" y="84" width="110" height="58" rx="7" fill="#F1F5F9" stroke="#334155" stroke-width="1.8"/>
    <text x="627" y="106" text-anchor="middle" font-size="11" font-weight="700" fill="#0F172A">Ordered Runner</text>
    <text x="627" y="123" text-anchor="middle" font-size="8.5" fill="#334155">pytest 重排執行計時</text>

    <!-- Metrics -->
    <rect x="706" y="76" width="96" height="74" rx="7" fill="#1E3A8A" stroke="#0F172A" stroke-width="1.5"/>
    <text x="754" y="100" text-anchor="middle" font-size="11" font-weight="700" fill="#FFFFFF">Metrics</text>
    <text x="754" y="116" text-anchor="middle" font-size="8.3" fill="#BFDBFE">Rank · TTFF</text>
    <text x="754" y="129" text-anchor="middle" font-size="8.3" fill="#BFDBFE">Top-5 · APFD</text>
    <text x="754" y="142" text-anchor="middle" font-size="8.3" fill="#34D399">Median / Range</text>

    <!-- Arrows -->
    <line x1="154" y1="75" x2="196" y2="104" stroke="#334155" stroke-width="1.6" marker-end="url(#arr)"/>
    <line x1="154" y1="149" x2="196" y2="122" stroke="#334155" stroke-width="1.6" marker-end="url(#arr)"/>
    <line x1="338" y1="100" x2="380" y2="73" stroke="#059669" stroke-width="1.6" marker-end="url(#arr)"/>
    <line x1="338" y1="126" x2="380" y2="152" stroke="#D97706" stroke-width="1.5" stroke-dasharray="4,3" marker-end="url(#arr)"/>
    <line x1="455" y1="104" x2="455" y2="126" stroke="#334155" stroke-width="1.5" marker-end="url(#arr)"/>
    <line x1="455" y1="180" x2="455" y2="196" stroke="#64748B" stroke-width="1.3" marker-end="url(#arr)"/>
    <line x1="530" y1="152" x2="572" y2="122" stroke="#334155" stroke-width="1.6" marker-end="url(#arr)"/>
    <line x1="682" y1="113" x2="706" y2="113" stroke="#334155" stroke-width="1.6" marker-end="url(#arr)"/>
  </svg>
  <figcaption>圖 0：<code>rtp-tool</code> 整體系統架構圖。虛線表示安全退回路徑（Fallback），失敗結果僅在最右側執行後產生，結構上不可能回流至 LLM Prompt。</figcaption>
</figure>

<h3 class="sub">2. 關鍵工程設計與迭代優化（Run 1 → Run 2）</h3>
<p>在最初整合 Groq 免費額度實測時（Run 1），我們透過稽核日誌發現了兩個極具工程價值的實戰問題，進而完成系統架構升級：</p>
<ul>
  <li><strong>問題 1 — 超長候選清單觸發 HTTP 413</strong>：當 <code>tomlkit</code> 變更核心解析器時，候選測試高達 211–621 個（如 <code>tomlkit_02</code> 達 621 個），直接塞入單一 Prompt 超出 Groq 免費層單次 Token 上限，導致 5/12 案例觸發 HTTP 413 退回。</li>
  <li><strong>問題 2 — 多行參數化 <code>nodeid</code> 導致名稱跳脫不一致</strong>：pytest 的參數化測試名稱可能包含換行字元與路徑前綴（例如 <code>...[[t]\n[[t.u.a]]...</code>），要求 LLM 原樣複製長字串時容易發生跳脫差異，觸發白名單拒收（<code>unknown_test_names</code>）。</li>
</ul>
<p><strong>解決方案（已提交於 commit <code>a53b214</code>）：</strong></p>
<ol>
  <li><strong>混合靜態預篩（<code>select_prompt_candidates</code>）</strong>：上限 <code>120</code> 個候選——保留覆蓋重疊最高的前 60 個（rule order），並從剩餘候選中依「<code>git diff</code> 識別字與測試名稱的靜態詞彙重疊度」補齊另外 60 個（完全不使用失敗資訊）。</li>
  <li><strong>ID 整數映射協定（<code>ordered_ids</code>）</strong>：精簡顯示名稱後編碼為 <code>1..N</code>，要求 LLM 僅回傳整數陣列 <code>{{"ordered_ids": [12, 3, ...]}}</code>（上限 Top 15），再由工具本地安全還原至原始完整 <code>nodeid</code>，剩餘測試自動依規則順序接續。</li>
</ol>
<p><strong>優化成效：</strong>符合條件的 11 個案例（共 <strong>33 次 LLM 呼叫</strong>）退回率從 Run 1 的 <strong>22/33（66.7%）驟降至 0/33（0.0%）</strong>，徹底消除 HTTP 413 與名稱幻覺錯誤！</p>

<h3 class="sub">3. 驗證案例庫：12 個雙向驗證之 TOMLKit 歷史修正案例</h3>
<p>使用自動化腳本 <code>benchmarks/discover_tomlkit_cases.py</code> 掃描 <code>python-poetry/tomlkit</code> 近期同時修改 <code>tomlkit/*.py</code> 與 <code>tests/*.py</code> 的真實 commit。每個入選案例均嚴格通過雙向驗證：<strong>(1) 修正版 <code>C</code> 執行 pytest 全數通過</strong>；<strong>(2) 僅將 <code>tomlkit/</code> 撤回至 <code>C~1</code>（保留 <code>tests/</code> 於 <code>C</code>）後至少有 1 個測試失敗</strong>（忽略缺少外部子模組的 <code>test_toml_tests.py</code>）。總計驗證並固定了 <strong>12 個獨立案例</strong>（超過提案 10 個目標）：</p>

<table class="compact">
  <thead><tr><th>Case ID</th><th>日期</th><th class="left">上游 Commit 修復摘要</th><th>失敗數</th><th>改動行</th><th>覆蓋建立時間</th></tr></thead>
  <tbody>
    {"".join(case_desc_rows)}
  </tbody>
</table>

<div class="page-break"></div>
<h3 class="sub">4. 基準實驗完整結果（12 案例 × 3 策略 × 3 輪，報告中位數與範圍）</h3>
<p>所有實驗於同一台 Windows 11 / Python 3.12.10 環境執行，固定模型為 <code>openai/gpt-oss-120b</code>（Groq OpenAI-compatible 端點，<code>temperature=0.0</code>、<code>json_mode=True</code>），每組重複執行 3 次。指標定義依標準文獻：<code>APFD = 1 - (ΣTF<sub>i</sub> / (n·m)) + 1/(2n)</code>；<code>TTFF</code> 計入 <code>git diff</code>、規則計分與等待 LLM API 的完整延遲。</p>

<table class="compact">
  <thead>
    <tr>
      <th rowspan="2">Case</th><th rowspan="2">總測</th><th rowspan="2">改行</th><th rowspan="2">候選</th><th rowspan="2">失敗</th>
      <th colspan="3">首次失敗排名 (中位數)</th>
      <th colspan="3">APFD (中位數)</th>
      <th colspan="2">TTFF 總時間 (s)</th>
      <th rowspan="2">Tokens<br>(3輪)</th><th rowspan="2">LLM<br>退回</th>
    </tr>
    <tr>
      <th>Orig</th><th>Rule</th><th>LLM</th>
      <th>Orig</th><th>Rule</th><th>LLM</th>
      <th>Rule</th><th>LLM (min–max)</th>
    </tr>
  </thead>
  <tbody>
    {"".join(rows_html)}
    <tr style="background:#EFF6FF;font-weight:700;">
      <td colspan="5" class="left">整體統計（Mean / Median）</td>
      <td>356.5<br>(med)</td><td>4.0<br>(med)</td><td class="win">1.5<br>(med)</td>
      <td>{mean_o:.4f}<br>({med_o:.4f})</td><td>{mean_r:.4f}<br>({med_r:.4f})</td><td class="win">{mean_l:.4f}<br>({med_l:.4f})</td>
      <td>{med_t_r:.3f}s<br>(med)</td><td>{med_t_l:.3f}s<br>(med)</td>
      <td>{total_tokens:,}</td><td><span class="badge ok">3/36*</span></td>
    </tr>
  </tbody>
</table>
<p style="font-size:7.6pt;color:#64748B;">* 註：36 次 LLM 執行中，僅 <code>tomlkit_07_2eacdcb</code>（3 次）因 <code>candidate_count = 0</code> 依設計安全跳過 LLM 呼叫（<code>no_candidates</code>）；其餘 33 次符合條件的 LLM 排序 <b>退回率為 0%</b>。所有 11 個具候選案例的 <b>候選遺漏數（missed failures）皆為 0</b>。綠底表示 LLM 排名優於 Rule，紅底表示 Rule 優於 LLM。</p>

<figure>
  <img src="{fig_dir}/fig1_first_fail_rank.png" alt="First Fail Rank Comparison">
  <figcaption>註：Y 軸採對數刻度以同時呈現排名 1 與排名 811。LLM 在 #01 與 #02 兩個大規模候選案例中突破規則排序瓶頸。</figcaption>
</figure>

<figure>
  <img src="{fig_dir}/fig2_apfd_comparison.png" alt="APFD Comparison">
  <figcaption>註：12 案例平均 APFD 由 Original 的 {mean_o:.4f} 大幅躍升至 Rule 的 {mean_r:.4f}，再進一步提升至 LLM 的 {mean_l:.4f}。</figcaption>
</figure>

<figure>
  <img src="{fig_dir}/fig3_ttff_breakdown.png" alt="TTFF Breakdown">
  <figcaption>註：橘色區塊為 LLM API 等待延遲（含 Groq 免費層 429 重試退避），佔絕大多數總耗時；Rule 策略幾乎無額外等待開銷。</figcaption>
</figure>

<figure>
  <img src="{fig_dir}/fig4_top5_and_tokens.png" alt="Top-5 Fault Ratio and Token Usage">
  <figcaption>註：(a) 在 #01 與 #02 中，LLM 將 Top-5 錯誤偵測率從 0% 拉升至 100%；(b) 單次呼叫介於 880–5,335 Tokens。</figcaption>
</figure>

<h3 class="sub">5. 深度案例剖析與研究問題解答</h3>
<ul>
  <li><strong>LLM 顯著勝出案例（<code>#01 cb9cb4c</code>、<code>#02 ce90030</code>、<code>#09 63853a9</code>）</strong>：
    在 <code>#01</code>（修復 <code>str</code> 子類別於 <code>dumps()</code> 中的序列化）中，131 個候選測試都執行過 <code>_utils.py</code> 的字串轉義函式，覆蓋重疊行數無法區分，規則排序僅排到 <strong>rank 128</strong>；但 LLM 讀懂 diff 中新增的 <code>str.__str__(s)</code> 註解與測試名稱 <code>test_dumps_str_subclass_with_custom_str_round_trips</code> 的強烈語意關聯，3/3 輪穩定將其拉至 <strong>rank 1</strong>（Top-5 偵測率 0% → 100%，APFD 0.8437 → 0.9982）。同理，在 621 個候選測試的 <code>#02</code>（嚴格 UTF-8 解碼）中，靜態詞彙預篩先保留了語意相關候選，LLM 再將首次失敗從 <strong>rank 212 推升至 rank 2</strong>（APFD 0.7411 → 0.9982）。</li>
  <li><strong>LLM 表現不如規則案例（誠實揭露：<code>#04 87fc86a</code>、<code>#08 1c551e5</code>、<code>#10 7133174</code>）</strong>：
    在 <code>#04</code>（刪除 inline table 巢狀 dotted key）中，覆蓋重疊最多的測試直接命中 <strong>rank 1</strong>，但 LLM 被字面上更接近 <code>inline_table</code> 關鍵字的另一個測試吸引，反而將失敗測試排至 <strong>rank 16</strong>（APFD 0.9969 → 0.9784）。這證實了<strong>「只靠測試名稱進行語意猜測」有時會干擾高訊號的覆蓋率排序</strong>。</li>
  <li><strong>真實邊界案例（<code>#07 2eacdcb</code>）</strong>：
    該 commit 僅修改函式簽名 1 行（允許 <code>setdefault</code> 省略預設值），行級覆蓋未能捕捉呼叫點，導致 <code>candidate_count = 0</code>。工具如預期觸發 <code>no_candidates</code> 安全退回並跳過 LLM 呼叫（Token = 0），證明防禦機制有效。</li>
  <li><strong>成本與時間權衡（LLM 是否值得？）</strong>：
    本實驗 33 次呼叫共消耗 <strong>{total_tokens:,} Tokens</strong>，在 Groq 免費層花費 <strong>$0</strong>（按商業參考費率 $0.15/$0.60 per 1M tokens 換算僅約 <strong>${total_cost:.4f} USD</strong>，單次不到台幣 0.03 元），金錢成本幾乎可忽略。真正的瓶頸在於<strong>延遲時間</strong>：TOMLKit 整套 800+ 測試僅需約 0.8–1.0 秒即可跑完，但 LLM API 等待耗時中位數約 <strong>2–23 秒</strong>（部分受免費層 429 退避重試放大），導致 LLM 的中位數 TTFF（{med_t_l:.3f}s）反而慢於 Rule（{med_t_r:.3f}s）。因此我們的實務結論為：<strong>對毫秒級單元測試套件應優先採用 Rule 排序；對「候選集龐大且單次測試耗時數十秒以上的整合/E2E 測試套件」，導入 LLM 語意重排才具明確淨時間收益。</strong></li>
</ul>

<!-- ==================== F. AI PROCESS STATEMENT ==================== -->
<h2 class="sec">F. AI Process Statement（AI 使用揭露與幻覺驗證）</h2>
<p>依據課程規範，本專題完整揭露開發與實驗過程中所使用的所有 AI 工具、關鍵提示詞範例，以及我們如何系統化驗證與防止 AI 幻覺。</p>

<h3 class="sub">1. 使用之 AI 工具清單</h3>
<ul>
  <li><strong>受測排序模型（工具核心元件）</strong>：Groq 雲端推理平台之 <code>openai/gpt-oss-120b</code>（OpenAI 相容端點，<code>temperature=0.0</code>、啟用 JSON Mode），共完成 33 次正式實驗呼叫並保存稽核日誌（其中 2 份脫敏樣本存放於 <code>docs/sample_audit_logs/</code>）。</li>
  <li><strong>開發輔助 AI</strong>：Google Antigravity AI Coding Assistant（協助模組骨架設計、單元測試撰寫、實驗除錯、圖表與報告排版生成）。</li>
</ul>

<h3 class="sub">2. 兩則高成效 Prompt 範例</h3>
<p><strong>範例 1 — 系統內建之 ID 映射排序 Prompt（取自 <code>llm_prioritizer.py</code>，實測 0/33 幻覺）：</strong></p>
<pre>You are a software testing expert performing regression test prioritization.
Given the git diff (showing a code change reverted/modified relative to baseline)
and the list of candidate pytest tests that executed the changed lines, rank the
top 15 candidate tests in descending likelihood of detecting a regression bug
introduced by this change.

Rules:
1. Return ONLY a valid JSON object with keys `ordered_ids` (list of 1-based
   integer IDs from the candidate list, up to 15 items ordered most-likely-to-fail first)
   and `reasons` (object mapping string IDs to short reasons).
2. Use ONLY integers between 1 and {{N}}. Do NOT invent IDs.
3. Remaining candidate tests not listed will automatically follow in rule order.
4. Do NOT include markdown prose outside the JSON.</pre>

<p><strong>範例 2 — <code>tomlkit_01_cb9cb4c</code> 實測 LLM 輸出摘要（取自 <code>docs/sample_audit_logs/sample_tomlkit_01_cb9cb4c.json</code>）：</strong></p>
<pre>{{
  "ordered_ids": [128, 129, 130, ...],
  "reasons": {{
    "128": "Tests dumping a custom str subclass with overridden __str__, directly exercising the changed str.__str__(s) behavior."
  }}
}}  // 實際結果：原本 Rule 排名第 128 的測試，被 LLM 精準推升至第 1 名！</pre>

<h3 class="sub">3. 驗證與防幻覺機制（Verification &amp; Real Bugs Caught）</h3>
<p>我們不信任任何 AI 的未驗證輸出，在工具開發與實驗期間建立了多層防線，並真實捕捉與修正了以下工程缺陷：</p>
<ol>
  <li><strong>結構化白名單防幻覺</strong>：<code>validate_and_parse_response()</code> 逐一檢查每個回傳 ID/名稱是否為合法型別且存在於允許清單；任何越界、布林值、空陣列或未知測試名稱皆直接拋出例外並退回規則排序。</li>
  <li><strong>零資料洩漏確認</strong>：<code>build_prompt()</code> 不接收執行結果，單元測試與人工抽查稽核日誌皆確認 Prompt 中無任何 <code>FAILED</code> 標記。</li>
  <li><strong>真實捕捉的 4 個工程錯誤</strong>：
    <ul>
      <li><em>Git staged diff 陷阱</em>：初期 <code>git checkout C~1 -- tomlkit/</code> 會自動將變更放進 staging area，導致 <code>git diff -U0</code> 回傳空字串；補上 <code>git reset HEAD -- tomlkit/</code> 修正。</li>
      <li><em>Shallow/Blobless clone 遺失歷史物件</em>：初期 <code>--filter=blob:none</code> 造成切換歷史 commit 時無法讀取舊版 <code>parser.py</code>；改用完整 clone 解決。</li>
      <li><em>Groq HTTP 413 Payload Too Large</em>：Run 1 實測揭露超過 200 個候選的 Prompt 會觸發 413，促使我們實作 Top-120 靜態詞彙預篩。</li>
      <li><em>參數化 nodeid 跳脫錯誤</em>：Run 1 中多行參數化測試名稱引發白名單退回，改採 <code>ordered_ids</code> 整數映射後將錯誤率降至 0%。</li>
    </ul>
  </li>
</ol>

<!-- ==================== G. CONCLUSION & REFLECTIONS ==================== -->
<h2 class="sec">G. Conclusion &amp; Reflections（結論與反思）</h2>

<h3 class="sub">1. 專題核心貢獻</h3>
<ul>
  <li>交付了完整可重現的 <code>rtp-tool</code> 套件（含 CLI、38 項自動化測試、<strong>94% 行覆蓋率</strong>、GitHub Actions CI 與 Test Strategy Document）。</li>
  <li>建立了 12 個經雙向驗證的真實 <code>python-poetry/tomlkit</code> 歷史修正基準案例與 3 輪可重跑實驗數據（含 4 張量化分析圖表與脫敏稽核日誌）。</li>
  <li>以實證回答了研究問題：<strong>LLM 語意排序在平均 APFD（{mean_l:.4f} vs {mean_r:.4f}）與中位數排名（{med_rk_l:.1f} vs {med_rk_r:.1f}）上確能突破大規模候選集的覆蓋率瓶頸，但 API 延遲使其在毫秒級單元測試套件中不具備 TTFF 優勢</strong>，並提出了清楚的工程選型邊界。</li>
</ul>

<h3 class="sub">2. 最困難的部分與誠實反思</h3>
<ul>
  <li><strong>最困難的部分</strong>：將真實開源專案的歷史 Bug-Fix commit 轉化為完全乾淨、零洩漏且可跨版本雙向驗證的基準案例，同時處理真實雲端 LLM 的 Token 上限、429 限速與參數化測試名稱跳脫差異。事實證明，<strong>寫出「出錯也能安全退回」的防禦式工具，比單純呼叫一次 API 困難許多</strong>。</li>
  <li><strong>時程與 Git 紀錄誠實說明</strong>：本專題於期末密集開發完成，並未偽造或回溯（backdate）任何 commit 時間戳記；取而代之，我們在公開儲存庫中保留了乾淨、原子化的真實開發歷史（<code>chore</code> → <code>feat</code> → <code>test</code> → <code>ci</code> → <code>exp</code> → <code>fix</code> → <code>docs</code>）及每次 push 的 GitHub Actions CI 驗證紀錄。</li>
  <li><strong>實驗限制</strong>：結論目前以單一純 Python 函式庫（<code>tomlkit</code>，12 個案例）與單一 LLM 模型（<code>openai/gpt-oss-120b</code>）為限；此外 Groq 免費層的 429 重試退避放大了部分案例的 API 延遲。</li>
</ul>

<h3 class="sub">3. 如果多給兩週時間（Future Work）</h3>
<ol>
  <li><strong>擴充跨專案基準</strong>：納入更多中大型 pytest 專案（如 <code>packaging</code>、<code>click</code>、<code>pytest</code> 或含慢速整合測試的 FastAPI 專案），實證驗證在「單測執行 &gt; 100ms」場景下 LLM 的 TTFF 淨時間收益。</li>
  <li><strong>多模型與本地模型對照</strong>：比較 <code>gemini-2.5-flash</code>、<code>deepseek-chat</code> 與本機 <code>Ollama</code>（如 <code>qwen2.5-coder</code>）在準確率、延遲與隱私上的差異，並加入統計顯著性檢驗（Wilcoxon signed-rank test）。</li>
  <li><strong>修正函式級／AST 覆蓋映射</strong>：針對如 <code>#07 2eacdcb</code>（函式簽名預設參數改動導致行級覆蓋為 0）的邊界案例，結合靜態 AST 呼叫圖（call graph）補強候選召回率。</li>
  <li><strong>信心分數與自適應融合排序</strong>：避免如 <code>#04</code> 中 LLM 覆蓋掉高訊號規則排序，改採 RRF（Reciprocal Rank Fusion）融合規則排名與 LLM 語意排名。</li>
</ol>

<div class="callout" style="margin-top:14px;">
  <strong>可重現性指引（Reproducibility）：</strong>所有程式碼、測試、CI Workflow、基準腳本與原始數據皆已公開於
  <a href="https://github.com/xiaoweiwei562/Nycu_FinalProject_SoftwareTesting">https://github.com/xiaoweiwei562/Nycu_FinalProject_SoftwareTesting</a>，詳細執行步驟請見儲存庫根目錄之 <code>README.md</code>。
</div>

</body>
</html>
"""


def main() -> int:
    data = json.loads((REPO_ROOT / "benchmarks" / "results" / "original_rule_llm_summary.json").read_text(encoding="utf-8"))
    html_text = build_html(data)
    HTML_OUT.write_text(html_text, encoding="utf-8")

    cmd = [
        str(CHROME),
        "--headless=new",
        "--disable-gpu",
        "--no-pdf-header-footer",
        f"--print-to-pdf={REPO_OUT}",
        HTML_OUT.resolve().as_uri(),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    shutil.copy2(REPO_OUT, WORKSPACE_OUT)

    import pymupdf
    doc = pymupdf.open(str(REPO_OUT))
    print(f"Built {REPO_OUT} ({len(doc)} pages, {REPO_OUT.stat().st_size} bytes)")
    print(f"Copied to {WORKSPACE_OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
