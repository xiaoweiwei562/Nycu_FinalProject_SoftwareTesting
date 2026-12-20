# Group 29 期末報告 12 分鐘講稿與現場 Demo 指南 (`DEMO_AND_SCRIPT.md`)

**時間分配**：12 分鐘報告（含 Demo）+ 3 分鐘 Q&A  
**簡報檔案**：`Group_29_Slides.pdf`（10 頁 16:9）  
**報告檔案**：`Group_29_FinalReport.pdf`（11 頁 A4）  
**報告人**：余政葳（315560001）

---

## 一、12 分鐘逐頁口語講稿建議

### Slide 1 — 封面（0:00 – 0:45）
> 「各位老師、助教、同學大家好，我是 Group 29 的余政葳，學號 315560001。我今天的期末專題類別是 Category 4 測試工具開發，題目是 **LLM Assisted Regression Test Prioritization Tool**。簡單來說，我們做了一個會先看覆蓋率、再結合 LLM 讀懂程式碼改動語意的迴歸測試排序工具，並在真實開源專案 `tomlkit` 上做了完整實證。」

### Slide 2 — 痛點 The Hook（0:45 – 1:45）
> 「為什麼要做這個工具？想像一下：你只改了幾行程式碼，結果整個 CI 測試套件有 822 個測試，真正會抓到 bug 的測試卻排在 **第 811 個**——這是我們在 `tomlkit` 抓到的真實案例。你要等 98.7% 的測試跑完才知道壞了。雖然用『覆蓋率規則排序』可以加快，但當底層模組被一兩百甚至六百個測試執行到時，規則排序分辨不出誰最相關。所以我們的研究問題是：**在同一批候選測試上，LLM 語意排序能不能贏過規則排序？如果算進等待 API 的時間與費用，還值不值得？**」

### Slide 3 — 系統架構與三種策略（1:45 – 3:00）
> 「這是 `rtp-tool` 的整體架構。輸入只有兩樣：`git diff -U0` 跟改動前收集的 `coverage.py` 每測試覆蓋紀錄。特別強調兩點設計：第一，我們自寫 pytest plugin 切換 context 到完整 `nodeid`，連參數化測試都精確區分；第二，**失敗結果只在最右邊執行完才出現，結構上不可能洩漏給 LLM**。我們比較三組：`original` 預設順序、`rule` 依重疊改動行數降冪、以及 `llm` 透過白名單驗證與安全退回機制做語意重排。」

### Slide 4 — Test Strategy（3:00 – 4:00）
> 「針對工具本身，我們落實了完整的 Test Strategy：包含 EP（程式碼改動、純文件、無改動、缺覆蓋紀錄）、BVA（改動行數 0 與 1、純新增、候選數 0 與 1、同分穩定排序），以及 7 種 Fault Injection（損毀 JSON、幻覺測試名稱、越界 ID、逾時、HTTP 錯誤、缺 API Key）。整套 **38 項測試全數通過，行覆蓋率 94%**，並已接上 GitHub Actions CI（Ubuntu / Python 3.12 綠燈通過）。」

### Slide 5 — 實驗設計（4:00 – 5:00）
> 「實證標的採用 `python-poetry/tomlkit`，我們寫了自動化腳本從上游 git 歷史雙向驗證出 **12 個獨立歷史修正案例**：在修正版 `C` 確認 754–822 個測試全部通過，再只撤回 `tomlkit/` 到上一版 `C~1`，確認有 1–20 個測試失敗。每個案例每組重複跑 **3 輪**，報告中位數與範圍，指標涵蓋首次失敗排名、TTFF 總時間、Top-5 偵測率與 APFD。」

### Slide 6 — 實驗結果 I：排名與 APFD（5:00 – 6:30）
> 「這是我們最關鍵的結果。看整體數據：**平均 APFD 從 Original 的 0.457，提升到 Rule 的 0.900，再進一步提升到 LLM 的 0.932；首次失敗排名中位數則從 356.5 降到 4.0，再降到 1.5！** 最戲劇化的是左圖前兩個案例：`#01` 從 811 → 128 → **LLM 直接第 1 名**；`#02` 從 304 → 212 → **LLM 第 2 名**，Top-5 偵測率都從 0% 變成 100%。所有 11 個有候選的案例，候選遺漏數都是 0。」

### Slide 7 — 實驗結果 II：TTFF 與成本權衡（6:30 – 7:45）
> 「那 LLM 真的值得嗎？我們誠實看右邊這張成本與時間圖。**金錢成本非常便宜**：33 次呼叫共用 120,150 tokens，在 Groq 免費層是 **0 元**，換算商業參考價也才 **$0.031 美元**。但真正的代價在**延遲時間**：TOMLKit 整套測試不到 1 秒就能跑完，而 LLM API 等待中位數要 **6.98 秒**（Rule 只要 0.27 秒）。所以我們的實務結論很清楚：**毫秒級小型單元測試套件優先用 Rule；如果是候選很多、單測要跑幾十秒的整合或 E2E 測試套件，LLM 語意重排才會有淨時間收益。**」

### Slide 8 — AI Process Statement 與幻覺防護（7:45 – 9:00）
> 「這一頁揭露我們的 AI 使用與防幻覺工程。我們在第一輪實測 Groq 時其實踩到兩個大坑：超過 200 個候選會觸發 **HTTP 413**，而 pytest 多行參數化名稱讓 LLM 複製時出現跳脫差異被白名單擋掉。我們馬上改良成 **Top-120 靜態詞彙預篩 + `ordered_ids` 整數編號映射**，結果 33 次符合條件的 LLM 呼叫退回率從 **66.7% 降到 0%（0/33）**！」

### Slide 9 — 挑戰與未來兩週（9:00 – 10:00）
> 「我們也誠實呈現 LLM 退步的案例：`#04` 中 LLM 被字面關鍵字誤導排第 16 名，不如 Rule 第 1 名；`#07` 因函式簽名只改 1 行導致覆蓋候選為 0，正好驗證了安全退回機制。Git 歷程方面我們沒有回溯偽造日期，而是用乾淨的原子化 commits 與 CI 綠燈記錄開發流程。如果多兩週，我們會擴充慢速整合測試專案、對照本地 Ollama 模型、加入 AST 呼叫圖與 RRF 混合排序。」

### Slide 10 — 現場 Live Demo（10:00 – 12:00）
> 「接下來用 1 分半鐘做 Happy Path Live Demo，給大家看我們的測試套件、覆蓋率、以及 `tomlkit` 真實歷史案例的排序結果！」

---

## 二、Happy Path Live Demo 指令（可直接複製貼上 PowerShell）

> **現場提醒（遵守課程 Demo 三大原則）**：
> 1. **放大終端機字體**：按 `Ctrl + +` 放大到後排清楚可讀（建議 18–20pt）。
> 2. **事前錄影備案**：上台前先用 Windows `Win + G` 或 OBS 錄下這 3 段指令的 60 秒畫面存到桌面；若現場網路/環境異常，**10 秒內立刻切到錄影**！
> 3. **PowerShell 語法提醒**：用 `;` 分隔指令，不要用 `&&`。

```powershell
# 步驟 1：進入專案資料夾
Set-Location 'D:\Backup\Folder\笔记\硕士\课程\软体测试\FinalProject\Nycu_FinalProject_SoftwareTesting'

# 步驟 2：展示工具自身 38 項測試全過 + 94% 行覆蓋率（約 8 秒）
coverage run --source=rtp_tool -m pytest -q; coverage report -m

# 步驟 3：展示 12 個 TOMLKit 真實歷史案例的 3 策略量化總表（瞬間完成）
Import-Csv benchmarks\results\original_rule_llm_summary.csv | Select-Object case_id, candidate_count, strategy, first_fail_rank_median, apfd_median, ttff_sec_median, any_fallback | Format-Table -AutoSize

# 步驟 4（選做）：展示脫敏 LLM 稽核日誌中的真實推理理由（#01 cb9cb4c: 128 → 1）
Get-Content docs\sample_audit_logs\sample_tomlkit_01_cb9cb4c.json | Select-Object -Last 25
```

*(現場不建議即時連 Groq API 以避免免費層 429 限速拖慢節奏，直接使用已保存的脫敏稽核日誌展示即可；若想展示實際跑 `original` vs `rule`，可先確認 `benchmarks/repos/tomlkit` 存在再執行 `python benchmarks/run_benchmark.py --strategies original rule --runs 1`。)*

---

## 三、Q&A 常見問題速答小抄

- **Q1：為什麼不直接把所有測試程式碼都塞給 LLM？**  
  A：實測 621 個候選會直接觸發 Groq 免費層 HTTP 413 並增加數倍延遲與 Token 成本；改用「規則 Top 60 + 靜態詞彙重疊 Top 60」共 120 個後，退回率降至 0% 且保留了 `#02`（原排 212）的正確失敗測試。
- **Q2：怎麼確保沒有資料洩漏（把失敗結果給 LLM）？**  
  A：`build_prompt()` 在程式碼介面層完全不接收 `ExecutionResult`，單元測試與稽核日誌都驗證 Prompt 中不含任何 `FAILED` 資訊。
- **Q3：怎麼處理 LLM 偶爾亂編測試名稱或逾時？**  
  A：使用 `ordered_ids`（1..N 整數白名單）與 `timeout_sec`，任何越界、損毀 JSON 或網路錯誤都會觸發自動退回 `rule` 排序並記錄 `fallback_reason`。
- **Q4：為什麼實驗中 LLM 的 TTFF 比 Rule 慢？那這個工具有什麼價值？**  
  A：因為 `tomlkit` 是毫秒級純 Python 函式庫，API 等待時間（2–23s）大於整套測試時間（~0.8s）；我們的貢獻在於**量化揭示這個適用邊界**：在大型慢速整合/E2E 測試套件中（省下 100+ 個測試即省下數十秒至數分鐘），LLM 的排名優勢（APFD 0.932 vs 0.900）就能轉化為明確的淨時間節省。
