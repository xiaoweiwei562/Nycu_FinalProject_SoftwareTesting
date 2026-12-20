# LLM Assisted Regression Test Prioritization Tool (`rtp-tool`)

**NYCU 軟體測試期末專題 — Group 29（Category 4：Testing Tool Development）**

這是一個基於 Python 的迴歸測試排序工具（Regression Test Prioritization Tool）。當程式碼發生改動時，工具會先以 `git diff` 與 `coverage.py`（每測試覆蓋行追蹤）篩選出相關候選測試，再比較三種執行順序策略能否更早發現回歸錯誤：

1. **`original`**：`pytest` 預設收集順序（Baseline）。
2. **`rule`**：依候選測試涵蓋的「改動行數」降冪排序（同分保留原順序）。
3. **`llm`**：將程式改動與候選測試原始碼片段送給 LLM 進行語意排序（**絕不提供失敗結果**），經嚴格 JSON / 白名單驗證，任何錯誤或逾時皆自動退回規則排序，並完整保存稽核日誌。

---

## 安裝方式 (Installation)

需求：Python >= 3.11、Git

```bash
git clone https://github.com/xiaoweiwei562/Nycu_FinalProject_SoftwareTesting.git
cd Nycu_FinalProject_SoftwareTesting
pip install -e .
```

## 快速執行 (How to Run)

### 1. 執行本工具測試套件與覆蓋率檢查
```bash
coverage run --source=rtp_tool -m pytest -v
coverage report -m
```

### 2. 建立目標專案的每測試覆蓋率紀錄（變更前基準版）
```bash
rtp-tool build-coverage \
  --repo /path/to/target_repo \
  --source-dir tomlkit \
  --output cov_map.json
```

### 3. 只計算排序結果
```bash
# 規則排序
rtp-tool prioritize --repo /path/to/target_repo --strategy rule --coverage-map cov_map.json

# LLM 排序（支援 gemini / deepseek / openai）
# 先設定環境變數：GEMINI_API_KEY 或 DEEPSEEK_API_KEY
rtp-tool prioritize --repo /path/to/target_repo --strategy llm --provider gemini --coverage-map cov_map.json
```

### 4. 排序並實際執行 pytest（含 TTFF / APFD / Top-5 指標）
```bash
rtp-tool run --repo /path/to/target_repo --strategy rule --coverage-map cov_map.json --output result.json
```

### 5. 重複執行基準比較（預設 3 次，輸出中位數與範圍）
```bash
rtp-tool benchmark --repo /path/to/target_repo --strategy rule --coverage-map cov_map.json --runs 3
```

---

## 專案結構

```text
├── .github/workflows/ci.yml        # GitHub Actions CI（pytest + coverage >= 85%）
├── docs/TEST_STRATEGY.md           # Test Strategy Document（EP / BVA / Risk / Fault Injection）
├── src/rtp_tool/
│   ├── diff_parser.py              # git diff -U0 解析與分類
│   ├── coverage_mapper.py          # 每測試 nodeid 覆蓋率收集
│   ├── pytest_runner.py            # 指定順序執行器與耗時量測
│   ├── rule_prioritizer.py         # 規則排序器
│   ├── llm_prioritizer.py          # LLM 排序器（驗證、退回、稽核日誌）
│   ├── metrics.py                  # APFD / first_fail_rank / TTFF / Top-5 占比 / 彙總
│   └── cli.py                      # 命令列介面
├── tests/                          # EP / BVA / Fault Injection / CLI / E2E 測試（34 passed, 94% cov）
└── benchmarks/                     # TOMLKit 真實歷史修正案例搜尋與對照實驗腳本
```

## 實證結果摘要（12 個 TOMLKit 真實歷史修正案例 × 3 輪）

採用 `python-poetry/tomlkit` 雙向驗證之 12 個獨立歷史 Bug-Fix 案例（修正版 `C` 全通、僅撤回 `tomlkit/` 至 `C~1` 後失敗），比較 `original`、`rule` 與 `llm`（Groq `openai/gpt-oss-120b`，`temperature=0.0`，Top-120 靜態預篩 + `ordered_ids` 整數白名單驗證）：

| 策略 | 平均 APFD | 中位數 APFD | 首次失敗排名中位數 | 中位數 TTFF (s) | 符合條件案例退回率 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`original`（預設順序）** | 0.4570 | 0.5292 | 356.5 | — | — |
| **`rule`（覆蓋改動行數）** | 0.8999 | 0.9878 | 4.0 | **0.267s** | — |
| **`llm`（`gpt-oss-120b`）** | **0.9318** | **0.9922** | **1.5** | 6.984s | **0 / 33 (0%)** |

- **突破案例**：`#01 cb9cb4c`（`811 → 128 → LLM Rank 1`）與 `#02 ce90030`（`304 → 212 → LLM Rank 2`），Top-5 錯誤偵測率皆從 `0% → 100%`。
- **邊界驗證**：`#07 2eacdcb`（1 行簽名改動，0 候選）成功觸發 `no_candidates` 安全退回並跳過 API 呼叫。
- **成本分析**：33 次呼叫共用 120,150 tokens（Groq 免費層 **$0**；商業參考費率約 **$0.0312 USD**）。

## 交付文件與報告

- **最終報告（11 頁 A4 PDF）**：[`docs/Group_29_FinalReport.pdf`](docs/Group_29_FinalReport.pdf)
- **簡報投影片（10 頁 16:9 PDF）**：[`docs/Group_29_Slides.pdf`](docs/Group_29_Slides.pdf)
- **12 分鐘講稿與 Demo 指南**：[`docs/DEMO_AND_SCRIPT.md`](docs/DEMO_AND_SCRIPT.md)
- **測試策略文件**：[`docs/TEST_STRATEGY.md`](docs/TEST_STRATEGY.md)
- **量化圖表**：[`docs/figures/`](docs/figures/)（4 張 300-DPI 比較圖）
- **脫敏 LLM 稽核日誌樣本**：[`docs/sample_audit_logs/`](docs/sample_audit_logs/)

*(完整說明與可重現腳本請見 [`benchmarks/`](benchmarks/) 目錄。)*
