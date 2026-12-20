"""Build Group_29_Slides.pdf (10 slides, 16:9 widescreen) via headless Chrome."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import statistics
import subprocess


CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
REPO_ROOT = Path(__file__).resolve().parent.parent
WORKSPACE_OUT = REPO_ROOT.parent / "Group_29_Slides.pdf"
REPO_OUT = REPO_ROOT / "docs" / "Group_29_Slides.pdf"
HTML_OUT = REPO_ROOT / "docs" / "slides.html"


def build_html(data: dict) -> str:
    cases = data["cases"]
    fig_dir = (REPO_ROOT / "docs" / "figures").resolve().as_uri()

    mean_o = statistics.mean(c["strategies"]["original"]["summary"]["apfd"]["median"] for c in cases)
    mean_r = statistics.mean(c["strategies"]["rule"]["summary"]["apfd"]["median"] for c in cases)
    mean_l = statistics.mean(c["strategies"]["llm"]["summary"]["apfd"]["median"] for c in cases)
    med_rk_o = statistics.median(c["strategies"]["original"]["summary"]["first_fail_rank"]["median"] for c in cases)
    med_rk_r = statistics.median(c["strategies"]["rule"]["summary"]["first_fail_rank"]["median"] for c in cases)
    med_rk_l = statistics.median(c["strategies"]["llm"]["summary"]["first_fail_rank"]["median"] for c in cases)
    med_t_r = statistics.median(c["strategies"]["rule"]["summary"]["time_to_first_failure_sec"]["median"] for c in cases)
    med_t_l = statistics.median(c["strategies"]["llm"]["summary"]["time_to_first_failure_sec"]["median"] for c in cases)
    total_tokens = sum(
        m.get("prompt_tokens", 0) + m.get("completion_tokens", 0)
        for c in cases
        for m in c["strategies"]["llm"]["meta"]
    )
    total_cost = sum(m.get("cost_usd", 0.0) for c in cases for m in c["strategies"]["llm"]["meta"])

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<title>Group 29 Slides — LLM Assisted Regression Test Prioritization Tool</title>
<style>
  @page {{
    size: 13.333in 7.5in;
    margin: 0;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 0;
    font-family: "Microsoft JhengHei", "PingFang TC", "Segoe UI", sans-serif;
    color: #0F172A;
    background: #FFFFFF;
  }}
  .slide {{
    width: 13.333in;
    height: 7.5in;
    padding: 0.58in 0.72in 0.52in 0.72in;
    position: relative;
    overflow: hidden;
    page-break-after: always;
    display: flex;
    flex-direction: column;
    background: #FFFFFF;
  }}
  .slide.dark {{
    background: linear-gradient(140deg, #0F172A 0%, #1E3A8A 62%, #0284C7 100%);
    color: #F8FAFC;
    justify-content: space-between;
  }}
  .header-bar {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    border-bottom: 3px solid #2563EB;
    padding-bottom: 10px;
    margin-bottom: 22px;
  }}
  .header-bar h2 {{
    margin: 0;
    font-size: 27pt;
    font-weight: 800;
    color: #0F172A;
  }}
  .header-bar .kicker {{
    font-size: 12pt;
    font-weight: 700;
    color: #2563EB;
    letter-spacing: 0.5px;
    text-transform: uppercase;
  }}
  .footer {{
    position: absolute;
    bottom: 0.24in;
    left: 0.72in;
    right: 0.72in;
    display: flex;
    justify-content: space-between;
    font-size: 10.5pt;
    color: #64748B;
    border-top: 1px solid #E2E8F0;
    padding-top: 6px;
  }}
  .dark .footer {{
    color: rgba(255,255,255,0.65);
    border-top-color: rgba(255,255,255,0.2);
  }}
  .title-pill {{
    display: inline-block;
    background: rgba(255,255,255,0.16);
    border: 1px solid rgba(255,255,255,0.35);
    padding: 6px 18px;
    border-radius: 999px;
    font-size: 13pt;
    font-weight: 600;
  }}
  .dark h1 {{
    font-size: 46pt;
    line-height: 1.15;
    margin: 22px 0 14px 0;
    font-weight: 800;
  }}
  .dark .subtitle {{
    font-size: 20pt;
    color: #E0F2FE;
    margin-bottom: 28px;
  }}
  .meta-box {{
    background: rgba(15,23,42,0.45);
    border-left: 5px solid #34D399;
    padding: 18px 24px;
    border-radius: 8px;
    font-size: 15pt;
    line-height: 1.7;
  }}
  .grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 26px; flex: 1; align-items: start; }}
  .grid-3 {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 20px; }}
  .grid-4 {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; }}
  .card {{
    background: #F8FAFC;
    border: 1.5px solid #CBD5E1;
    border-radius: 12px;
    padding: 18px 20px;
  }}
  .card.blue {{ background: #EFF6FF; border-color: #93C5FD; }}
  .card.green {{ background: #ECFDF5; border-color: #6EE7B7; }}
  .card.amber {{ background: #FFFBEB; border-color: #FCD34D; }}
  .card.slate {{ background: #0F172A; color: #F8FAFC; border-color: #0F172A; }}
  .card h3 {{ margin: 0 0 10px 0; font-size: 17pt; color: #1E3A8A; }}
  .card.green h3 {{ color: #065F46; }}
  .card.amber h3 {{ color: #92400E; }}
  .card.slate h3 {{ color: #34D399; }}
  .big-num {{ font-size: 42pt; font-weight: 800; line-height: 1.05; color: #1D4ED8; }}
  .big-num.green {{ color: #059669; }}
  .big-num.red {{ color: #DC2626; }}
  .big-num.amber {{ color: #D97706; }}
  p, li {{ font-size: 15pt; line-height: 1.48; margin: 0 0 8px 0; }}
  ul {{ padding-left: 22px; margin: 6px 0; }}
  code {{ font-family: Consolas, monospace; background: #E2E8F0; padding: 2px 6px; border-radius: 4px; font-size: 13.5pt; }}
  pre {{
    background: #0F172A;
    color: #E2E8F0;
    padding: 14px 18px;
    border-radius: 8px;
    font-family: Consolas, monospace;
    font-size: 12.2pt;
    line-height: 1.48;
    margin: 6px 0;
  }}
  img.chart {{
    width: 100%;
    max-height: 3.7in;
    object-fit: contain;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    background: #FFFFFF;
  }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5pt; }}
  th {{ background: #1E3A8A; color: #FFF; padding: 8px 10px; border: 1px solid #1E3A8A; }}
  td {{ padding: 7px 10px; border: 1px solid #CBD5E1; text-align: center; }}
  tr:nth-child(even) td {{ background: #F8FAFC; }}
  .note {{ font-size: 11.5pt; color: #475569; margin-top: 6px; }}
</style>
</head>
<body>

<!-- SLIDE 1: TITLE -->
<section class="slide dark">
  <div>
    <span class="title-pill">NYCU Software Testing Final Project · Category 4 · Group 29</span>
    <h1>LLM Assisted Regression<br>Test Prioritization Tool</h1>
    <div class="subtitle">結合覆蓋率預篩與 LLM 語意排序之自動化迴歸測試工具實證研究</div>
  </div>
  <div class="meta-box">
    <div><strong>報告人</strong>：余政葳（學號：315560001）</div>
    <div><strong>類別</strong>：Category 4 — Testing Tool Development（AI-Assisted）</div>
    <div><strong>實證標的</strong>：python-poetry/tomlkit（12 個真實歷史修正案例 × 3 輪）</div>
    <div><strong>GitHub</strong>：github.com/xiaoweiwei562/Nycu_FinalProject_SoftwareTesting</div>
  </div>
  <div class="footer"><span>Group 29 · 余政葳</span><span>1 / 10</span></div>
</section>

<!-- SLIDE 2: THE HOOK -->
<section class="slide">
  <div class="header-bar">
    <h2>痛點：關鍵回歸測試排在最後，回饋太慢！</h2>
    <span class="kicker">01 · The Problem</span>
  </div>
  <div class="grid-3" style="margin-bottom:24px;">
    <div class="card">
      <div class="big-num red">811 / 822</div>
      <p style="margin-top:8px;"><strong>tomlkit #01 真實案例</strong><br>預設順序要跑完 <b>98.7%</b> 的測試套件，才抓到第一個失敗。</p>
    </div>
    <div class="card amber">
      <div class="big-num amber">131–621</div>
      <p style="margin-top:8px;"><strong>規則排序的瓶頸</strong><br>底層模組改動時，數百個測試重疊行數相同，無法分辨語意相關性。</p>
    </div>
    <div class="card blue">
      <div class="big-num">RQ</div>
      <p style="margin-top:8px;"><strong>LLM 真的值得嗎？</strong><br>計入 API 等待時間與成本後，LLM 能否勝過規則排序？</p>
    </div>
  </div>
  <div class="card slate">
    <h3>本專題目標：打造可重現、具安全防線的實證工具 <code>rtp-tool</code></h3>
    <p>同一批候選測試、<strong>零失敗資訊洩漏</strong>、嚴格比較 <code>original</code> vs <code>rule</code> vs <code>llm</code>（含延遲與費用）。</p>
  </div>
  <div class="footer"><span>Group 29 · LLM Assisted Regression Test Prioritization Tool</span><span>2 / 10</span></div>
</section>

<!-- SLIDE 3: THE APPROACH -->
<section class="slide">
  <div class="header-bar">
    <h2>系統架構與三種排序策略</h2>
    <span class="kicker">02 · Approach</span>
  </div>
  <div style="text-align:center;margin-bottom:18px;">
    <svg viewBox="0 0 880 215" width="96%" xmlns="http://www.w3.org/2000/svg" style="font-family: Microsoft JhengHei, sans-serif;">
      <defs>
        <marker id="a2" markerWidth="9" markerHeight="9" refX="8" refY="3" orient="auto">
          <path d="M0,0 L0,6 L9,3 z" fill="#334155"/>
        </marker>
      </defs>
      <rect x="4" y="4" width="872" height="207" rx="12" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="2"/>
      <rect x="24" y="34" width="142" height="58" rx="8" fill="#DBEAFE" stroke="#2563EB" stroke-width="2"/>
      <text x="95" y="59" text-anchor="middle" font-size="14" font-weight="700" fill="#1E3A8A">git diff -U0</text>
      <text x="95" y="79" text-anchor="middle" font-size="11" fill="#334155">程式碼 / 非程式分類</text>

      <rect x="24" y="120" width="142" height="58" rx="8" fill="#DBEAFE" stroke="#2563EB" stroke-width="2"/>
      <text x="95" y="145" text-anchor="middle" font-size="14" font-weight="700" fill="#1E3A8A">coverage.py</text>
      <text x="95" y="165" text-anchor="middle" font-size="11" fill="#334155">精確 pytest nodeid 對應</text>

      <rect x="210" y="74" width="156" height="66" rx="8" fill="#EFF6FF" stroke="#1D4ED8" stroke-width="2.2"/>
      <text x="288" y="101" text-anchor="middle" font-size="14.5" font-weight="700" fill="#1E3A8A">Rule Prioritizer</text>
      <text x="288" y="122" text-anchor="middle" font-size="11" fill="#334155">改動行重疊數降冪</text>

      <rect x="410" y="28" width="166" height="68" rx="8" fill="#ECFDF5" stroke="#059669" stroke-width="2.2"/>
      <text x="493" y="54" text-anchor="middle" font-size="14" font-weight="700" fill="#065F46">LLM Reranker</text>
      <text x="493" y="73" text-anchor="middle" font-size="10.5" fill="#065F46">Top-120 + ID 整數映射</text>
      <text x="493" y="88" text-anchor="middle" font-size="10" fill="#334155">Groq gpt-oss-120b</text>

      <rect x="410" y="120" width="166" height="60" rx="8" fill="#FEF3C7" stroke="#D97706" stroke-width="2"/>
      <text x="493" y="145" text-anchor="middle" font-size="13.5" font-weight="700" fill="#92400E">Validator &amp; Fallback</text>
      <text x="493" y="165" text-anchor="middle" font-size="10.5" fill="#78350F">1..N 白名單 / 逾時退回 Rule</text>

      <rect x="618" y="74" width="124" height="66" rx="8" fill="#F1F5F9" stroke="#334155" stroke-width="2"/>
      <text x="680" y="101" text-anchor="middle" font-size="13.5" font-weight="700" fill="#0F172A">Ordered Runner</text>
      <text x="680" y="122" text-anchor="middle" font-size="10.5" fill="#334155">pytest 順序執行計時</text>

      <rect x="768" y="64" width="92" height="86" rx="8" fill="#1E3A8A"/>
      <text x="814" y="92" text-anchor="middle" font-size="13.5" font-weight="700" fill="#FFF">Metrics</text>
      <text x="814" y="112" text-anchor="middle" font-size="10.5" fill="#BFDBFE">Rank · TTFF</text>
      <text x="814" y="129" text-anchor="middle" font-size="10.5" fill="#34D399">Top-5 · APFD</text>

      <line x1="166" y1="63" x2="210" y2="96" stroke="#334155" stroke-width="2" marker-end="url(#a2)"/>
      <line x1="166" y1="149" x2="210" y2="118" stroke="#334155" stroke-width="2" marker-end="url(#a2)"/>
      <line x1="366" y1="95" x2="410" y2="62" stroke="#059669" stroke-width="2" marker-end="url(#a2)"/>
      <line x1="366" y1="120" x2="410" y2="150" stroke="#D97706" stroke-width="1.8" stroke-dasharray="5,4" marker-end="url(#a2)"/>
      <line x1="493" y1="96" x2="493" y2="120" stroke="#334155" stroke-width="2" marker-end="url(#a2)"/>
      <line x1="576" y1="150" x2="618" y2="118" stroke="#334155" stroke-width="2" marker-end="url(#a2)"/>
      <line x1="742" y1="107" x2="768" y2="107" stroke="#334155" stroke-width="2" marker-end="url(#a2)"/>
    </svg>
  </div>
  <div class="grid-3">
    <div class="card"><h3>① Original (Baseline)</h3><p>維持 <code>pytest</code> 預設收集順序，不需額外資訊，作為效能對照下界。</p></div>
    <div class="card blue"><h3>② Rule-Based</h3><p>以覆蓋改動行數降冪排序、同分保留原順序；缺紀錄或無候選自動退回。</p></div>
    <div class="card green"><h3>③ LLM Reranking</h3><p>只傳送 diff 與候選測試（<strong>絕不含失敗結果</strong>），支援 Gemini / DeepSeek / Groq / OpenAI。</p></div>
  </div>
  <div class="footer"><span>Group 29 · LLM Assisted Regression Test Prioritization Tool</span><span>3 / 10</span></div>
</section>

<!-- SLIDE 4: TEST STRATEGY -->
<section class="slide">
  <div class="header-bar">
    <h2>Test Strategy：EP / BVA / 錯誤注入 / CI 自動化</h2>
    <span class="kicker">03 · Test Strategy</span>
  </div>
  <div class="grid-2">
    <div>
      <table>
        <thead><tr><th>測試技術</th><th>具體驗證項目</th></tr></thead>
        <tbody>
          <tr><td><b>EP 等價類</b></td><td>程式碼改動 / 純文件檔（<code>.md</code>, <code>.toml</code>）/ 無改動 / 缺覆蓋紀錄</td></tr>
          <tr><td><b>BVA 邊界值</b></td><td>改動行數 <code>0, 1</code>、純新增 <code>start=0</code>、候選數 <code>0, 1, 151</code>、同分穩定排序</td></tr>
          <tr><td><b>Fault Injection</b></td><td>損毀 JSON、幻覺名稱、越界 ID、空清單、Timeout、HTTP 5xx、缺 API Key</td></tr>
          <tr><td><b>E2E 整合</b></td><td>臨時 Git repo 完整驗證基線 → 覆蓋收集 → 注入 Bug → 3 策略重排</td></tr>
        </tbody>
      </table>
    </div>
    <div class="card green" style="display:flex;flex-direction:column;justify-content:center;gap:14px;">
      <div>
        <div class="big-num green">38 / 38</div>
        <p style="font-weight:700;color:#065F46;">單元、容錯、CLI 與整合測試全數通過</p>
      </div>
      <div>
        <div class="big-num">94%</div>
        <p style="font-weight:700;color:#1E3A8A;">總行覆蓋率（GitHub Actions 強制 &ge; 85%）</p>
      </div>
      <p class="note">CI：Ubuntu + Python 3.12 · <code>.github/workflows/ci.yml</code> · 綠燈通過 ✓</p>
    </div>
  </div>
  <div class="footer"><span>Group 29 · LLM Assisted Regression Test Prioritization Tool</span><span>4 / 10</span></div>
</section>

<!-- SLIDE 5: EXPERIMENT DESIGN -->
<section class="slide">
  <div class="header-bar">
    <h2>實驗設計：12 個真實 TOMLKit 歷史修正案例</h2>
    <span class="kicker">04 · Evaluation Setup</span>
  </div>
  <div class="grid-4" style="margin-bottom:22px;">
    <div class="card blue"><div class="big-num">12</div><p>雙向驗證之獨立歷史 Bug-Fix 案例</p></div>
    <div class="card"><div class="big-num" style="color:#0F172A;">754–822</div><p>每個案例完整 pytest 測試數</p></div>
    <div class="card green"><div class="big-num green">3 輪</div><p>每組重複 3 次，報中位數與範圍</p></div>
    <div class="card amber"><div class="big-num amber">0%</div><p>LLM 呼叫資料洩漏（絕無失敗結果）</p></div>
  </div>
  <div class="card">
    <h3>雙向驗證流程（<code>benchmarks/discover_tomlkit_cases.py</code>）</h3>
    <ol style="font-size:15.5pt;line-height:1.65;">
      <li>挑選上游 <code>python-poetry/tomlkit</code> 同時改動 <code>tomlkit/*.py</code> 與 <code>tests/*.py</code> 的 commit <code>C</code>。</li>
      <li>在修正版 <code>C</code> 建立每測試覆蓋率紀錄（耗時約 3.4–4.6 秒），並確認全套測試 <strong>100% 通過</strong>。</li>
      <li>僅將 <code>tomlkit/</code> 撤回至 <code>C~1</code>（保留 <code>tests/</code> 於 <code>C</code>），確認<strong>至少 1 個測試失敗</strong>（實際 1–20 個）。</li>
      <li>指標：<code>first_fail_rank</code>、<code>TTFF</code>（含 LLM 等待）、<code>Top-5 偵測率</code>、<code>APFD</code>、<code>missed_failures</code>、<code>Tokens / Cost</code>。</li>
    </ol>
  </div>
  <div class="footer"><span>Group 29 · LLM Assisted Regression Test Prioritization Tool</span><span>5 / 10</span></div>
</section>

<!-- SLIDE 6: RESULTS I -->
<section class="slide">
  <div class="header-bar">
    <h2>實驗結果 I：首次失敗排名與 APFD 大幅提升</h2>
    <span class="kicker">05 · Key Results</span>
  </div>
  <div class="grid-2" style="gap:18px;">
    <div>
      <img class="chart" src="{fig_dir}/fig1_first_fail_rank.png" alt="Rank">
      <p class="note"><strong>排名中位數：</strong>Original <b>{med_rk_o:.1f}</b> → Rule <b>{med_rk_r:.1f}</b> → <b style="color:#059669;">LLM {med_rk_l:.1f}</b></p>
    </div>
    <div>
      <img class="chart" src="{fig_dir}/fig2_apfd_comparison.png" alt="APFD">
      <p class="note"><strong>平均 APFD：</strong>Original <b>{mean_o:.4f}</b> → Rule <b>{mean_r:.4f}</b> → <b style="color:#059669;">LLM {mean_l:.4f}</b></p>
    </div>
  </div>
  <div class="card green" style="margin-top:-12px;padding:14px 20px;">
    <p style="margin:0;font-size:14.5pt;"><strong>🔥 突破案例：</strong><code>#01 cb9cb4c</code>（811 → 128 → <b>LLM 第 1 名</b>）與 <code>#02 ce90030</code>（304 → 212 → <b>LLM 第 2 名</b>），Top-5 偵測率皆從 <b>0% → 100%</b>！</p>
  </div>
  <div class="footer"><span>Group 29 · LLM Assisted Regression Test Prioritization Tool</span><span>6 / 10</span></div>
</section>

<!-- SLIDE 7: RESULTS II -->
<section class="slide">
  <div class="header-bar">
    <h2>實驗結果 II：TTFF 延遲與 Token 成本 — LLM 值得嗎？</h2>
    <span class="kicker">05 · Cost-Benefit</span>
  </div>
  <div class="grid-2" style="gap:18px;">
    <div>
      <img class="chart" src="{fig_dir}/fig3_ttff_breakdown.png" alt="TTFF">
      <p class="note"><strong>中位數 TTFF：</strong>Rule <b>{med_t_r:.3f}s</b> vs LLM <b>{med_t_l:.3f}s</b>（API 等待佔主導）</p>
    </div>
    <div>
      <img class="chart" src="{fig_dir}/fig4_top5_and_tokens.png" alt="Top5 & Tokens">
      <p class="note"><strong>33 次總 Token：</strong><b>{total_tokens:,}</b>（Groq 免費層 <b>$0</b>；商業參考價約 <b>${total_cost:.4f}</b>）</p>
    </div>
  </div>
  <div class="card amber" style="margin-top:16px;padding:12px 18px;">
    <p style="margin:0;font-size:14.5pt;"><strong>實務結論：</strong>毫秒級小型單元測試套件 → <b>優先用 Rule</b>；候選龐大且單測耗時數十秒之整合/E2E 套件 → <b>LLM 語意重排最具淨效益</b>！</p>
  </div>
  <div class="footer"><span>Group 29 · LLM Assisted Regression Test Prioritization Tool</span><span>7 / 10</span></div>
</section>

<!-- SLIDE 8: AI DISCLOSURE -->
<section class="slide">
  <div class="header-bar">
    <h2>AI Process Statement 與幻覺防護實例</h2>
    <span class="kicker">06 · AI Transparency</span>
  </div>
  <div class="grid-2">
    <div class="card blue">
      <h3>使用的 AI 工具</h3>
      <ul>
        <li><strong>受測排序模型：</strong>Groq <code>openai/gpt-oss-120b</code>（<code>temp=0.0</code>、JSON Mode）</li>
        <li><strong>開發輔助：</strong>Google Antigravity Coding Assistant（骨架、測試、除錯、圖表與排版）</li>
        <li><strong>稽核透明度：</strong>保存完整 Prompt、Token 與原始回覆 JSON（附脫敏樣本）</li>
      </ul>
    </div>
    <div class="card green">
      <h3>幻覺防護與真實抓錯（Run 1 → Run 2）</h3>
      <ul>
        <li><b>Run 1 觸發 HTTP 413：</b>621 個候選爆量 → 新增 <b>Top-120 靜態詞彙預篩</b></li>
        <li><b>Run 1 名稱跳脫錯誤：</b>多行參數化 nodeid 失敗 → 改用 <b><code>ordered_ids</code> (1..N 整數白名單)</b></li>
        <li><b>成效：</b>符合條件的 33 次呼叫退回率從 <b>66.7% → 0.0%（0/33）</b>！</li>
      </ul>
    </div>
  </div>
  <pre style="margin-top:18px;">// 實際 LLM 輸出（tomlkit_01_cb9cb4c，Rule 原排 128 → LLM 推升至 Rank 1）
{{"ordered_ids": [128, 129, 130, ...],
 "reasons": {{"128": "Tests dumping a custom str subclass with overridden __str__"}}}}</pre>
  <div class="footer"><span>Group 29 · LLM Assisted Regression Test Prioritization Tool</span><span>8 / 10</span></div>
</section>

<!-- SLIDE 9: CHALLENGES & LESSONS -->
<section class="slide">
  <div class="header-bar">
    <h2>挑戰、誠實反思與未來兩週藍圖</h2>
    <span class="kicker">07 · Reflections</span>
  </div>
  <div class="grid-2">
    <div class="card amber">
      <h3>遭遇的困難與誠實揭露</h3>
      <ul>
        <li><code>git checkout C~1 -- tomlkit/</code> 會 stage 變更，導致 diff 為空 → 補 <code>git reset HEAD</code>。</li>
        <li><b>#04 案例 LLM 輸給 Rule（16 vs 1）</b>：單看測試名稱可能被字面關鍵字誤導。</li>
        <li><b>#07 案例覆蓋率盲點</b>：1 行函式簽名改動導致 <code>0</code> 候選（安全退回驗證成功）。</li>
        <li><b>Git 歷程誠實原則：</b>不回溯日期，以乾淨原子化 commits + CI 綠燈呈現真實開發過程。</li>
      </ul>
    </div>
    <div class="card blue">
      <h3>如果多給兩週時間（Future Work）</h3>
      <ul>
        <li><b>跨專案慢速套件基準：</b>擴充 <code>packaging</code> / FastAPI 整合測試，驗證 TTFF 淨時間收益。</li>
        <li><b>多模型與本地 Ollama 對照：</b>比較 Gemini / DeepSeek / Qwen-Coder 延遲與隱私成本。</li>
        <li><b>AST 呼叫圖補強：</b>解決 #07 函式簽名預設參數的行級覆蓋盲點。</li>
        <li><b>RRF 混合排序：</b>融合 Rule 排名與 LLM 語意排名，避免 #04 退步現象。</li>
      </ul>
    </div>
  </div>
  <div class="footer"><span>Group 29 · LLM Assisted Regression Test Prioritization Tool</span><span>9 / 10</span></div>
</section>

<!-- SLIDE 10: DEMO & CONCLUSION -->
<section class="slide dark" style="justify-content:space-between;">
  <div>
    <span class="title-pill">08 · Live Demo (Happy Path) &amp; Conclusion</span>
    <h1 style="font-size:38pt;margin:18px 0 14px 0;">結論與現場 Demo</h1>
    <div class="grid-3" style="margin-bottom:20px;">
      <div class="meta-box" style="padding:14px 18px;">
        <div style="font-size:28pt;font-weight:800;color:#34D399;">0.932</div>
        <div style="font-size:12.5pt;">LLM 平均 APFD（勝過 Rule 0.900 與 Original 0.457）</div>
      </div>
      <div class="meta-box" style="padding:14px 18px;">
        <div style="font-size:28pt;font-weight:800;color:#34D399;">0 / 33</div>
        <div style="font-size:12.5pt;">符合條件案例之 LLM 幻覺或 API 失敗退回率</div>
      </div>
      <div class="meta-box" style="padding:14px 18px;">
        <div style="font-size:28pt;font-weight:800;color:#34D399;">38/38</div>
        <div style="font-size:12.5pt;">pytest 全數通過 · 94% 覆蓋率 · CI 綠燈</div>
      </div>
    </div>
    <pre style="background:rgba(15,23,42,0.75);border:1px solid rgba(255,255,255,0.22);font-size:13pt;"># Happy Path Live Demo Commands (PowerShell)
coverage run --source=rtp_tool -m pytest -q; coverage report -m
python benchmarks/run_benchmark.py --strategies original rule --runs 1
Get-Content benchmarks\\results\\original_rule_llm_summary.csv | Select-Object -First 7</pre>
  </div>
  <div style="display:flex;justify-content:space-between;align-items:center;font-size:16pt;color:#E0F2FE;">
    <span><strong>Thank You! Q &amp; A</strong></span>
    <span style="font-size:13pt;">github.com/xiaoweiwei562/Nycu_FinalProject_SoftwareTesting</span>
  </div>
  <div class="footer"><span>Group 29 · 余政葳 (315560001)</span><span>10 / 10</span></div>
</section>

</body>
</html>
"""


def main() -> int:
    data = json.loads((REPO_ROOT / "benchmarks" / "results" / "original_rule_llm_summary.json").read_text(encoding="utf-8"))
    HTML_OUT.write_text(build_html(data), encoding="utf-8")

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
    print(f"Built {REPO_OUT} ({len(doc)} slides, {REPO_OUT.stat().st_size} bytes)")
    print(f"Copied to {WORKSPACE_OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
