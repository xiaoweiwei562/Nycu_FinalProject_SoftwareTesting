# LLM Assisted Regression Test Prioritization Tool (`rtp-tool`)

NYCU Software Testing 期末專題 / Group 29 / Category 4 (Testing Tool Development)

用 Python 做的 regression test prioritization 工具
程式改動後先用 `git diff` 抓出有動到的行，再用 `coverage.py` 找出改動前執行過這些行的測試作為 candidate tests，最後比較幾種執行順序哪一種比較早跑到失敗的測試

1. `original`: pytest 原本的收集順序 (baseline)
2. `rule`: 依每個測試踩到幾行 changed lines 由多到少排，分數一樣保留原本順序
3. `lexical`: 對照組，不呼叫 LLM，只看測試名稱跟 `git diff` 的識別字重疊幾個 token，用來確認 LLM 的提升是不是只來自名稱比對
4. `llm`: 把 `git diff` 跟 candidate tests 交給 LLM 重排，不會給它任何失敗結果。收到回覆後會檢查 JSON 格式跟 ID 範圍，格式不對或 timeout 就改用 `rule` 的順序，每次呼叫的 prompt / 回覆 / token 紀錄都會存下來
5. `rrf`: 用 Reciprocal Rank Fusion 把 `rule` 跟 `llm` 兩份排名合併

## 安裝

需求 Python >= 3.11 跟 Git

```bash
git clone https://github.com/xiaoweiwei562/Nycu_FinalProject_SoftwareTesting.git
cd Nycu_FinalProject_SoftwareTesting
pip install -e .
```

## How to Run

### 1. 跑工具自己的 pytest 跟 coverage
```bash
coverage run --source=rtp_tool -m pytest -v
coverage report -m
```

### 2. 建立修改前的 per-test coverage map
```bash
rtp-tool build-coverage \
  --repo /path/to/target_repo \
  --source-dir tomlkit \
  --output cov_map.json
```

### 3. 只算排序結果
```bash
# rule 排序
rtp-tool prioritize --repo /path/to/target_repo --strategy rule --coverage-map cov_map.json

# 名稱比對對照組 (不需要 API key)
rtp-tool prioritize --repo /path/to/target_repo --strategy lexical --coverage-map cov_map.json

# LLM 排序 (支援 groq / gemini / deepseek / openai / claude_cli)
# 先設定環境變數 GROQ_API_KEY / GEMINI_API_KEY / DEEPSEEK_API_KEY
# claude_cli 不用 API key，改用已登入的 Claude Code CLI: --provider claude_cli --model claude-sonnet-5-5
rtp-tool prioritize --repo /path/to/target_repo --strategy llm --provider groq --coverage-map cov_map.json

# Hybrid RRF (rule + LLM)
rtp-tool prioritize --repo /path/to/target_repo --strategy rrf --provider groq --coverage-map cov_map.json
```

### 4. 排序後直接跑 pytest 並算出 APFD / TTFF / Top-5
```bash
rtp-tool run --repo /path/to/target_repo --strategy rule --coverage-map cov_map.json --output result.json
```

### 5. 重複跑 N 次取中位數跟範圍
```bash
rtp-tool benchmark --repo /path/to/target_repo --strategy rule --coverage-map cov_map.json --runs 3
```

### 6. 重跑實驗

```bash
git clone https://github.com/python-poetry/tomlkit.git benchmarks/repos/tomlkit
git -C benchmarks/repos/tomlkit checkout cb9cb4c

# Study 1: 12 個 bug-fix commit。輸出檔名是 <strategies 用底線串起來>_summary.json
python benchmarks/run_benchmark.py --strategies original rule llm --provider groq --model openai/gpt-oss-120b --runs 3
python benchmarks/run_benchmark.py --strategies lexical --runs 3
python benchmarks/run_benchmark.py --strategies llm --provider groq --model openai/gpt-oss-20b --runs 3 --out-dir benchmarks/results/model_20b
python benchmarks/run_benchmark.py --strategies llm --provider claude_cli --model claude-sonnet-5-5 --timeout 120 --out-dir benchmarks/results/model_claude

# Study 2: 用 mutant 植入 regression，只讓舊測試去抓
python benchmarks/run_mutation_study.py discover --seed 29 --target 40
python benchmarks/run_mutation_study.py prepare
python benchmarks/run_mutation_study.py llm --tag 120b --model openai/gpt-oss-120b
python benchmarks/run_mutation_study.py llm --tag 20b --model openai/gpt-oss-20b
python benchmarks/run_mutation_study.py llm --tag claude --provider claude_cli --model claude-sonnet-5-5 --limit 40 --workers 4 --timeout 120
python benchmarks/run_mutation_study.py execute --llm-tags 120b 20b claude --limit 33
python benchmarks/run_mutation_study.py execute --llm-tags claude --limit 40 --out-name mutation_summary_claude40

# 統計檢定、圖表、工具自己的 mutation score (統計檢定需要 scipy: pip install -e ".[analysis]")
python benchmarks/analyze_stats_and_rrf.py
python benchmarks/generate_charts.py
python benchmarks/analyze_validity.py
python benchmarks/generate_validity_charts.py
python benchmarks/self_mutation_score.py
```

## 專案結構

```text
├── .github/workflows/ci.yml        # GitHub Actions CI (pytest + coverage >= 85%)
├── docs/
│   ├── TEST_STRATEGY.md            # Test Strategy Document (EP / BVA / Risk / Fault Injection / Mutation Testing)
│   ├── figures/                    # 實驗比較圖
│   └── sample_audit_logs/          # 4 份去除金鑰的 LLM 呼叫紀錄樣本
├── src/rtp_tool/
│   ├── diff_parser.py              # 解析 git diff -U0
│   ├── coverage_mapper.py          # 收集 per-test coverage (含完整 pytest nodeid)
│   ├── pytest_runner.py            # 按指定順序跑 pytest 並計時
│   ├── rule_prioritizer.py         # rule 排序
│   ├── lexical_prioritizer.py      # 名稱比對對照組 (不呼叫 LLM)
│   ├── hybrid_prioritizer.py       # Hybrid RRF (rule + LLM)
│   ├── mutation.py                 # 單行 mutant 產生器
│   ├── llm_prioritizer.py          # LLM 排序 (5 種 provider / 格式檢查 / fallback / log)
│   ├── metrics.py                  # APFD / first fail rank / TTFF / Top-5
│   └── cli.py                      # CLI 入口
├── tests/                          # EP / BVA / Hypothesis PBT / fault injection / CLI / E2E (94 passed, 95% coverage)
└── benchmarks/                     # Study 1 (bug-fix commit)、Study 2 (mutant 植入的 regression)、統計檢定與圖表腳本
```

## 實驗結果摘要

實驗分成兩個 study，加上一個不呼叫 LLM 的對照組 `lexical`。LLM 用了兩家供應商的三個模型: Groq 上的 `openai/gpt-oss-120b`、`openai/gpt-oss-20b`，以及透過 Claude Code CLI 呼叫的 Claude Sonnet 5.5 (`claude-sonnet-5-5`)。三個模型拿到同一份 user prompt (git diff 加 candidate 測試名稱，沒有測試程式碼，也沒有任何執行結果)；Claude 另外有一行固定的 system prompt，CLI 自己還會加一段沒有記錄在 log 裡的固定內容 (約 0.9k tokens)

### Study 1: TOMLKit 的 12 個 bug-fix commit

從 `python-poetry/tomlkit` 挑了 12 個獨立的 bug-fix commit，確認修正版 `C` 全部通過、只把 `tomlkit/` 撤回 `C~1` 後有測試失敗，每個案例每組跑 3 次。下表的 p 值都沒有做多重比較校正

| 策略 | Mean APFD | Median APFD | Median First-Fail Rank | Median TTFF (s) | LLM Fallback (of 36) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `original` | 0.4570 | 0.5292 | 356.5 | — | — |
| `rule` | 0.8999 | 0.9878 | 4.0 | 0.267s | — |
| `lexical` (不呼叫 LLM) | 0.9249 | 0.9857 | 2.5 | 0.522s | — |
| `llm` (`gpt-oss-20b`) | 0.9318 | 0.9888 | 1.5 | 5.383s | 10/36 (3 次 no_candidates、4 次 HTTP 413、2 次 HTTP 400、1 次 HTTP 429) |
| `llm` (`gpt-oss-120b`) | 0.9318 | 0.9922 | 1.5 | 6.984s | 3/36 (僅 no_candidates) |
| `llm` (Claude Sonnet 5.5) | 0.9373 | 0.9962 | 1.0 | 5.236s | 3/36 (僅 no_candidates) |
| `hybrid RRF` (rule + 120B, k=60) | 0.9263 | 0.9882 | 4.0 | — | — |

- 這 12 個案例的 60 個失敗測試裡有 60 個是 fix commit 自己新增的 (parent commit 裡沒有那個測試函式)，名稱通常直接描述那個 bug
- 所以 `lexical` 只比對名稱就能把 `#01` 從 rule 的 128 名排到第 1 名 (三個 LLM 也是第 1 名)，`#02` 從 212 排到 28 (LLM 第 2 名)。`llm_120b` 對 `lexical` 的 APFD 是 `W/T/L = 6/3/3, p = 0.1641`
- `llm_120b` 對 `rule` 逐案例看是 `W/T/L = 3/5/4, p = 0.8125`，平均 APFD 比較高主要來自 `#01` 跟 `#02` 兩個案例
- Claude 對 `rule` 是 `W/T/L = 5/6/1, p = 0.1562`，對 `lexical` 是 `7/4/1, p = 0.0391` (未校正)。`#04` 排第 1 名 (120B 是 16)，`#10` 排第 4 名 (rule 是 36)
- `rule` / `llm_120b` / `rrf` 對 `original` 都是 `W/T/L = 11/1/0, p = 0.0010`
- `20B` 的 7 次 fallback 都是 API 層的錯誤，不是模型輸出被 validator 擋下；它跟 `120B` 的 mean APFD 一樣，有一部分是因為 fallback 的那幾次直接用了 rule 順序

### Study 2: 用 mutant 植入的 regression (只有舊測試能抓)

在 TOMLKit commit `cb9cb4c` 上用 `rtp_tool.mutation` 產生 1,247 個單行 mutant，固定 seed 抽樣評估 73 個 (22 個沒被任何測試抓到、3 個讓測試收集失敗、8 個讓超過 10% 的測試失敗)，留下 40 個。`tests/` 完全不動，失敗的都是原本就存在的測試。Groq free tier 每個模型一天 100 次請求，3 輪跑不完，所以三個模型一起比較時用抽樣順序的前 33 個；Claude 沒有這個限制，另外報告完整 40 個的結果 (40 個包含那 33 個，不是獨立的驗證)

單行 mutant 只改到一行，所有 candidate 的 rule 分數都是 1，所以 `rule` 在這個 study 等於「用 coverage 篩出 candidate 後照原本的收集順序」。把 candidate 隨機洗牌的 APFD 期望值是 0.9674 (33 個) / 0.9696 (40 個)，比 `rule` 略高

三個模型共用的 33 個 mutant (Holm 校正的範圍是這 33 個上的全部 16 組 APFD 比較):

| 策略 | Mean APFD | Median Rank | Mean Rank | 第 1 名就失敗 | 前 5 名內 | Median TTFF | LLM Fallback |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `original` | 0.3706 | 411.0 | 383.1 | 1 | 2 | 0.811s | — |
| `rule` | 0.9642 | 2.0 | 11.1 | 16 | 29 | 0.476s | — |
| `lexical` (不呼叫 LLM) | 0.9667 | 2.0 | 11.8 | 15 | 27 | 0.477s | — |
| `llm` (`gpt-oss-20b`) | 0.9661 | 1.0 | 10.9 | 21 | 28 | 11.242s | 3/96 |
| `llm` (`gpt-oss-120b`) | 0.9710 | 1.0 | 8.0 | 18 | 28 | 10.920s | 0/96 |
| `llm` (Claude Sonnet 5.5) | 0.9722 | 1.0 | 7.3 | 21 | 31 | 5.433s | 0/96 |
| `hybrid RRF` (rule + 120B) | 0.9688 | 2.0 | 8.5 | 16 | 30 | 10.913s | — |
| `hybrid RRF` (rule + Claude) | 0.9698 | 2.0 | 8.2 | 16 | 31 | 5.433s | — |

- `rule` 對 `original`: `W/T/L = 32/1/0`，Holm 校正後 `p < 0.0001`
- `lexical` 對 `rule`: `W/T/L = 7/19/7, p = 0.9749`。名稱比對在 33 個裡改變了 14 個案例的 first-fail rank，有贏有輸，淨效果接近 0
- `llm_120b` 對 `rule`: `W/T/L = 14/14/5, p = 0.1704` (Holm 0.6815)
- `llm_20b` 對 `rule`: `W/T/L = 15/13/5, p = 0.0302` (Holm 0.2719)；mean APFD 0.9661 沒有比 `lexical` 的 0.9667 高
- `llm_claude` 對 `rule`: `W/T/L = 18/11/4, p = 0.0060` (Holm 0.0725)；對 `lexical` 是 `18/10/5, p = 0.0059`；對 `llm_120b` 是 `12/19/2` (Holm 0.0429)

Claude 在完整 40 個 mutant (Holm 校正的範圍是這 6 組 APFD 比較):

| 策略 | Mean APFD | Median Rank | Mean Rank | 第 1 名就失敗 | 前 5 名內 | LLM Fallback |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `original` | 0.3908 | 372.0 | 372.6 | 1 | 3 | — |
| `rule` | 0.9670 | 2.0 | 11.2 | 19 | 33 | — |
| `lexical` (不呼叫 LLM) | 0.9706 | 1.0 | 10.1 | 21 | 33 | — |
| `llm` (Claude Sonnet 5.5) | 0.9755 | 1.0 | 6.2 | 28 | 38 | 0/117 |
| `hybrid RRF` (rule + Claude) | 0.9728 | 1.5 | 7.5 | 20 | 36 | — |

- `llm_claude` 對 `rule`: `W/T/L = 22/13/5, p = 0.0020` (Holm 0.0061)；對 `lexical` 是 `20/13/7, p = 0.0051` (Holm 0.0102)
- 40 個裡有 12 個不管怎麼排結果都一樣 (沒有 candidate，或 candidate 全部都會失敗)。在剩下 28 個裡 Claude 對 `rule` 是 `22/2/4`

這個結果要打幾個折扣 (都只讀已存的結果重算，沒有重跑 pytest，細節在 `validity_summary.json`):

| 檢查 | Claude 對 `rule` (40 個) | 說明 |
| :--- | :--- | :--- |
| 以函式為單位 | `15/11/5, p = 0.0333` (Holm 0.0970) | 40 個 mutant 只落在 31 個函式，`TOMLFile.read` 一個函式就有 5 個；同一函式的 mutant 取平均後再檢定，校正後不到 0.05。對 `lexical` 是 `15/11/5` (Holm 0.0476) |
| 對隨機順序期望值 | `18/17/5, p = 0.0012` | `rule` 在這裡沒有排序資訊，跟洗牌的期望值比才知道 Claude 多做到多少 |
| 固定失敗名單 | `22/14/4, p = 0.0005` (Holm 0.0022) | `mut_10` 有測試會受執行順序影響 (失敗數 18 或 20)，改用 discover 階段的失敗名單計分 |
| 名稱比對也讀 hunk header | 對 `lexical_hunk`: `20/14/6, p = 0.0015` | LLM 的 prompt 看得到 `@@` 那行的函式名稱，原本的 `lexical` 沒有讀 |

- Claude 贏 `rule` 的 22 個案例裡，有 9 個 `lexical` 也贏 `rule`，這幾個案例佔 Claude 對 `rule` APFD 增益的 64%

### 結論

- 用 coverage 篩出 candidate (`rule`) 是主要的效益來源: mean APFD 在 Study 1 從 0.46 到 0.90，Study 2 從 0.37 到 0.96，都達統計顯著
- LLM 在 Study 1 贏 `rule` 的部分大多可以用名稱比對解釋
- Study 2 的測試不是為這些 bug 寫的。`gpt-oss` 兩個模型贏多輸少，校正後都不顯著。Claude Sonnet 5.5 在各種算法下方向一致，逐個 mutant 檢定是顯著的，直接對名稱比對也贏；但 mutant 以函式為單位合併後，對 `rule` 只剩未校正 `p = 0.0333`。所以目前是「有一致的跡象，還不能下定論」，而且 APFD 的差距只有 0.01 左右
- TOMLKit 整套測試大約 1 到 2 秒就能跑完，加上 API 等待時間後 LLM 的 TTFF 比 `rule` 慢很多，這種測試套件直接用 `rule` 就好。測試很慢的專案會不會划算，這次沒有量測
- 限制: 只有一個專案、兩家供應商的三個模型；Study 2 的 mutant 是單行運算子替換，比真實的 regression 簡單；prompt 只有 diff 跟測試名稱 (工具裡「candidate 不超過 15 個時附上測試原始碼」的功能在這些實驗裡因為 nodeid 帶有路徑前綴而沒有生效)；Claude 透過 CLI 呼叫無法固定 temperature，延遲含 CLI 啟動時間；Groq 的延遲含 free tier 的 429 等待

完整統計在 [`benchmarks/results/validity_summary.json`](benchmarks/results/validity_summary.json)，測試策略跟工具自己的 mutation testing 請看 [`docs/TEST_STRATEGY.md`](docs/TEST_STRATEGY.md)
