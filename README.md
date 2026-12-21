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

# LLM 排序 (支援 groq / gemini / deepseek / openai)
# 先設定環境變數 GROQ_API_KEY / GEMINI_API_KEY / DEEPSEEK_API_KEY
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

# Study 2: 用 mutant 植入 regression，只讓舊測試去抓
python benchmarks/run_mutation_study.py discover --seed 29 --target 40
python benchmarks/run_mutation_study.py prepare
python benchmarks/run_mutation_study.py llm --tag 120b --model openai/gpt-oss-120b
python benchmarks/run_mutation_study.py llm --tag 20b --model openai/gpt-oss-20b
python benchmarks/run_mutation_study.py execute --llm-tags 120b 20b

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
│   ├── llm_prioritizer.py          # LLM 排序 (格式檢查 / fallback / log)
│   ├── metrics.py                  # APFD / first fail rank / TTFF / Top-5
│   └── cli.py                      # CLI 入口
├── tests/                          # EP / BVA / Hypothesis PBT / fault injection / CLI / E2E (80 passed, 95% coverage, mutation score 93%)
└── benchmarks/                     # Study 1 (bug-fix commit)、Study 2 (mutant 植入的 regression)、統計檢定與圖表腳本
```

## 實驗結果摘要

實驗分成兩個 study，加上一個不呼叫 LLM 的對照組 `lexical`

### Study 1: TOMLKit 的 12 個 bug-fix commit

從 `python-poetry/tomlkit` 挑了 12 個獨立的 bug-fix commit，確認修正版 `C` 全部通過、只把 `tomlkit/` 撤回 `C~1` 後有測試失敗，每個案例每組跑 3 次

| 策略 | Mean APFD | Median APFD | Median First-Fail Rank | Median TTFF (s) | LLM Fallback (of 36) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `original` | 0.4570 | 0.5292 | 356.5 | — | — |
| `rule` | 0.8999 | 0.9878 | 4.0 | 0.267s | — |
| `lexical` (不呼叫 LLM) | 0.9249 | 0.9857 | 2.5 | 0.522s | — |
| `llm` (`gpt-oss-20b`) | 0.9318 | 0.9888 | 1.5 | 5.383s | 10/36 (含 3 次 no_candidates) |
| `llm` (`gpt-oss-120b`) | 0.9318 | 0.9922 | 1.5 | 6.984s | 3/36 (僅 no_candidates) |
| `hybrid RRF` (k=60) | 0.9263 | 0.9882 | 4.0 | — | — |

- 這 12 個案例的 60 個失敗測試裡有 60 個是 fix commit 自己新增的 (parent commit 裡沒有那個測試函式)，名稱通常直接描述那個 bug
- 所以 `lexical` 只比對名稱就能把 `#01` 從 rule 的 128 名排到第 1 名 (LLM 也是第 1 名)，`#02` 從 212 排到 28 (LLM 第 2 名)。`llm_120b` 對 `lexical` 的 APFD 是 `W/T/L = 6/3/3, p = 0.1641`
- Wilcoxon signed-rank test (n=12): `rule` / `llm_120b` / `rrf` 對 `original` 都是 `W/T/L = 11/1/0, p = 0.0010`；`llm_120b` 對 `rule` 是 `W/T/L = 3/5/4, p = 0.8125`
- `hybrid RRF` 把 `#04` 從 LLM 的 16 名救回第 1 名，`20B` 跟 `120B` 的 mean APFD 一樣但 fallback 多了 7 次

### Study 2: 用 mutant 植入的 33 個 regression (只有舊測試能抓)

在 TOMLKit commit `cb9cb4c` 上用 `rtp_tool.mutation` 產生 1,247 個單行 mutant，固定 seed 抽樣評估 73 個 (22 個沒被任何測試抓到、3 個讓測試收集失敗、8 個讓超過 10% 的測試失敗)，留下 40 個。Groq free tier 每個模型一天 100 次請求，3 輪跑不完，所以分析用抽樣順序的前 33 個。`tests/` 完全不動，失敗的都是原本就存在的測試

| 策略 | Mean APFD | Median Rank | Mean Rank | 第 1 名就失敗 | 前 5 名內 | Median TTFF | LLM Fallback |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `original` | 0.3706 | 411.0 | 383.1 | 1 | 2 | 0.867s | — |
| `rule` | 0.9642 | 2.0 | 11.1 | 16 | 29 | 0.514s | — |
| `lexical` (不呼叫 LLM) | 0.9667 | 2.0 | 11.8 | 15 | 27 | 0.516s | — |
| `llm` (`gpt-oss-20b`) | 0.9661 | 1.0 | 10.9 | 21 | 28 | 11.289s | 3/96 |
| `llm` (`gpt-oss-120b`) | 0.9710 | 1.0 | 8.0 | 18 | 28 | 10.940s | 0/96 |
| `hybrid RRF` (rule + 120B) | 0.9688 | 2.0 | 8.5 | 16 | 30 | 10.930s | — |

- `rule` 對 `original`: `W/T/L = 32/1/0`，Holm 校正後 `p < 0.0001`
- `lexical` 對 `rule`: `W/T/L = 7/19/7, p = 0.9749`。舊測試的名稱跟 mutant 沒有關係，名稱比對在這裡沒有效果
- `llm_120b` 對 `rule`: `W/T/L = 14/14/5, p = 0.1710` (Holm 校正後 0.6841)，贏多輸少但未達統計顯著。對 `lexical` 是 `14/13/6, p = 0.1304`
- `llm_20b` 對 `rule`: `W/T/L = 15/13/5`，未校正 `p = 0.0303`，Holm 校正後 0.2726

### 結論

- coverage-based `rule` 排序是主要的效益來源，兩個 study 都把 mean APFD 從 0.4 左右拉到 0.9 以上，而且達統計顯著
- LLM 在 Study 1 贏 `rule` 的部分大多可以用名稱比對解釋。在排除名稱線索的 Study 2，LLM 仍然贏多輸少，但差距小，目前的樣本數不足以說它穩定比 `rule` 好
- TOMLKit 整套測試不到 1 秒就能跑完，加上 API 等待時間後 LLM 的 TTFF 比 `rule` 慢很多，這種測試套件直接用 `rule` 就好
- 限制: 只有一個專案跟 Groq 上的兩個模型，Study 2 的 mutant 是單行運算子替換，比真實的 regression 簡單

完整統計在 [`benchmarks/results/validity_summary.json`](benchmarks/results/validity_summary.json)，測試策略跟工具自己的 mutation testing 請看 [`docs/TEST_STRATEGY.md`](docs/TEST_STRATEGY.md)
