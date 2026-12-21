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

# Study 1: 12 個 bug-fix commit (original / rule / lexical 不需要 API key)
python benchmarks/run_benchmark.py --strategies original rule lexical --runs 3
python benchmarks/run_benchmark.py --strategies llm --provider groq --model openai/gpt-oss-120b --runs 3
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
│   └── sample_audit_logs/          # 2 份去除金鑰的 LLM 呼叫紀錄樣本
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
├── tests/                          # EP / BVA / Hypothesis PBT / fault injection / CLI / E2E (90 passed, 95% coverage, mutation score 93%)
└── benchmarks/                     # Study 1 (bug-fix commit)、Study 2 (mutant 植入的 regression)、統計檢定與圖表腳本
```

## 實驗結果摘要

實驗分成兩個 study，加上一個不呼叫 LLM 的對照組 `lexical`。LLM 用了兩家供應商的三個模型: Groq 上的 `openai/gpt-oss-120b`、`openai/gpt-oss-20b`，以及透過 Claude Code CLI 呼叫的 Claude Sonnet 5.5 (`claude-sonnet-5-5`)，三個模型拿到同一份 prompt

### Study 1: TOMLKit 的 12 個 bug-fix commit

從 `python-poetry/tomlkit` 挑了 12 個獨立的 bug-fix commit，確認修正版 `C` 全部通過、只把 `tomlkit/` 撤回 `C~1` 後有測試失敗，每個案例每組跑 3 次

| 策略 | Mean APFD | Median APFD | Median First-Fail Rank | Median TTFF (s) | LLM Fallback (of 36) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `original` | 0.4570 | 0.5292 | 356.5 | — | — |
| `rule` | 0.8999 | 0.9878 | 4.0 | 0.267s | — |
| `lexical` (不呼叫 LLM) | 0.9249 | 0.9857 | 2.5 | 0.522s | — |
| `llm` (`gpt-oss-20b`) | 0.9318 | 0.9888 | 1.5 | 5.383s | 10/36 (含 3 次 no_candidates) |
| `llm` (`gpt-oss-120b`) | 0.9318 | 0.9922 | 1.5 | 6.984s | 3/36 (僅 no_candidates) |
| `llm` (Claude Sonnet 5.5) | 0.9373 | 0.9962 | 1.0 | 5.236s | 3/36 (僅 no_candidates) |
| `hybrid RRF` (rule + 120B, k=60) | 0.9263 | 0.9882 | 4.0 | — | — |

- 這 12 個案例的 60 個失敗測試裡有 60 個是 fix commit 自己新增的 (parent commit 裡沒有那個測試函式)，名稱通常直接描述那個 bug
- 所以 `lexical` 只比對名稱就能把 `#01` 從 rule 的 128 名排到第 1 名 (兩個 LLM 也是第 1 名)，`#02` 從 212 排到 28 (LLM 第 2 名)。`llm_120b` 對 `lexical` 的 APFD 是 `W/T/L = 6/3/3, p = 0.1641`
- Claude 對 `rule` 是 `W/T/L = 5/6/1, p = 0.1562`，對 `lexical` 是 `7/4/1, p = 0.0391`。`#04` 排第 1 名 (120B 是 16)，`#10` 排第 4 名 (rule 是 36)
- Wilcoxon signed-rank test (n=12): `rule` / `llm_120b` / `rrf` 對 `original` 都是 `W/T/L = 11/1/0, p = 0.0010`；`llm_120b` 對 `rule` 是 `W/T/L = 3/5/4, p = 0.8125`
- `hybrid RRF` 把 `#04` 從 120B 的 16 名救回第 1 名，`20B` 跟 `120B` 的 mean APFD 一樣但 fallback 多了 7 次

### Study 2: 用 mutant 植入的 regression (只有舊測試能抓)

在 TOMLKit commit `cb9cb4c` 上用 `rtp_tool.mutation` 產生 1,247 個單行 mutant，固定 seed 抽樣評估 73 個 (22 個沒被任何測試抓到、3 個讓測試收集失敗、8 個讓超過 10% 的測試失敗)，留下 40 個。`tests/` 完全不動，失敗的都是原本就存在的測試。Groq free tier 每個模型一天 100 次請求，3 輪跑不完，所以三個模型一起比較時用抽樣順序的前 33 個；Claude 沒有這個限制，另外報告完整 40 個的結果

三個模型共用的 33 個 mutant:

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
- `lexical` 對 `rule`: `W/T/L = 7/19/7, p = 0.9749`。舊測試的名稱跟 mutant 沒有關係，名稱比對在這裡沒有效果
- `llm_120b` 對 `rule`: `W/T/L = 14/14/5, p = 0.1710` (Holm 校正後 0.6841)，贏多輸少但未達統計顯著
- `llm_20b` 對 `rule`: `W/T/L = 15/13/5`，未校正 `p = 0.0303`，Holm 校正後 0.2726
- `llm_claude` 對 `rule`: `W/T/L = 18/11/4, p = 0.0061`；這 33 個 mutant 上共 16 組 APFD 比較，一起做 Holm 校正後是 0.0729，差一點沒過 0.05。對 `lexical` 是 `18/10/5, p = 0.0065`，對 `llm_120b` 是 `12/19/2` (Holm 0.0429)

Claude 在完整 40 個 mutant:

| 策略 | Mean APFD | Median Rank | Mean Rank | 第 1 名就失敗 | 前 5 名內 | LLM Fallback |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `original` | 0.3908 | 372.0 | 372.6 | 1 | 3 | — |
| `rule` | 0.9670 | 2.0 | 11.2 | 19 | 33 | — |
| `lexical` (不呼叫 LLM) | 0.9706 | 1.0 | 10.1 | 21 | 33 | — |
| `llm` (Claude Sonnet 5.5) | 0.9755 | 1.0 | 6.2 | 28 | 38 | 0/117 |
| `hybrid RRF` (rule + Claude) | 0.9728 | 1.5 | 7.5 | 20 | 36 | — |

- `llm_claude` 對 `rule`: `W/T/L = 22/13/5, p = 0.0021` (Holm 校正後 0.0063)，達統計顯著；對 `lexical` 是 `20/13/7` (Holm 0.0110)
- 敏感度分析: `mut_10` 有測試的結果會隨執行順序改變。用 discover 階段固定的失敗名單重算 33 個 mutant，`llm_claude` 對 `rule` 是 `18/12/3, p = 0.0015` (Holm 0.0131)，`llm_120b` 對 `rule` 是 `14/15/4, p = 0.0776` (Holm 0.3104)

### 結論

- coverage-based `rule` 排序是主要的效益來源，兩個 study 都把 mean APFD 從 0.4 左右拉到 0.9 以上，而且達統計顯著
- LLM 在 Study 1 贏 `rule` 的部分大多可以用名稱比對解釋
- 在排除名稱線索的 Study 2，結果要看模型: `gpt-oss-120b` 贏多輸少但證據不足；Claude Sonnet 5.5 在完整 40 個 mutant 上顯著優於 `rule` 跟 `lexical`，在 33 個共用子集上未校正 `p = 0.0061`、最保守的校正後 0.0729。APFD 的差距只有 0.01 左右，因為 `rule` 已經把失敗測試排在很前面
- TOMLKit 整套測試不到 1 秒就能跑完，加上 API 等待時間後 LLM 的 TTFF 比 `rule` 慢很多，這種測試套件直接用 `rule` 就好
- 限制: 只有一個專案、兩家供應商的三個模型；Study 2 的 mutant 是單行運算子替換，比真實的 regression 簡單；Claude 透過 CLI 呼叫無法固定 temperature，延遲含 CLI 啟動時間

完整統計在 [`benchmarks/results/validity_summary.json`](benchmarks/results/validity_summary.json)，測試策略跟工具自己的 mutation testing 請看 [`docs/TEST_STRATEGY.md`](docs/TEST_STRATEGY.md)
