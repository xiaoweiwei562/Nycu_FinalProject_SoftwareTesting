# LLM Assisted Regression Test Prioritization Tool (`rtp-tool`)

NYCU Software Testing 期末專題 / Group 29 / Category 4 (Testing Tool Development)

用 Python 做的 regression test prioritization 工具
程式改動後先用 `git diff` 抓出有動到的行，再用 `coverage.py` 找出改動前執行過這些行的測試作為 candidate tests，最後比較三種執行順序哪一種比較早跑到失敗的測試

1. `original`: pytest 原本的收集順序 (baseline)
2. `rule`: 依每個測試踩到幾行 changed lines 由多到少排，分數一樣保留原本順序
3. `llm`: 把 `git diff` 跟 candidate tests 交給 LLM 重排，不會給它任何失敗結果。收到回覆後會檢查 JSON 格式跟 ID 範圍，格式不對或 timeout 就改用 `rule` 的順序，每次呼叫的 prompt / 回覆 / token 紀錄都會存下來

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

# LLM 排序 (支援 groq / gemini / deepseek / openai)
# 先設定環境變數 GROQ_API_KEY / GEMINI_API_KEY / DEEPSEEK_API_KEY
rtp-tool prioritize --repo /path/to/target_repo --strategy llm --provider groq --coverage-map cov_map.json
```

### 4. 排序後直接跑 pytest 並算出 APFD / TTFF / Top-5
```bash
rtp-tool run --repo /path/to/target_repo --strategy rule --coverage-map cov_map.json --output result.json
```

### 5. 重複跑 N 次取中位數跟範圍
```bash
rtp-tool benchmark --repo /path/to/target_repo --strategy rule --coverage-map cov_map.json --runs 3
```

## 專案結構

```text
├── .github/workflows/ci.yml        # GitHub Actions CI (pytest + coverage >= 85%)
├── docs/
│   ├── TEST_STRATEGY.md            # Test Strategy Document (EP / BVA / Risk / Fault Injection)
│   ├── figures/                    # 實驗比較圖
│   └── sample_audit_logs/          # 2 份去除金鑰的 LLM 呼叫紀錄樣本
├── src/rtp_tool/
│   ├── diff_parser.py              # 解析 git diff -U0
│   ├── coverage_mapper.py          # 收集 per-test coverage (含完整 pytest nodeid)
│   ├── pytest_runner.py            # 按指定順序跑 pytest 並計時
│   ├── rule_prioritizer.py         # rule 排序
│   ├── llm_prioritizer.py          # LLM 排序 (格式檢查 / fallback / log)
│   ├── metrics.py                  # APFD / first fail rank / TTFF / Top-5
│   └── cli.py                      # CLI 入口
├── tests/                          # EP / BVA / Hypothesis PBT / fault injection / CLI / E2E (45 passed, 94% coverage)
└── benchmarks/                     # TOMLKit bug-fix commit 搜尋、雙模型對照、RRF 與 Wilcoxon 檢定腳本
```

## TOMLKit 實驗結果摘要

從 `python-poetry/tomlkit` 挑了 12 個獨立的 bug-fix commit 做測試，確認修正版 `C` 全部通過、只把 `tomlkit/` 撤回 `C~1` 後有測試失敗
每個案例每組跑 3 次，比較 `original`、`rule`、`llm` (Groq `gpt-oss-20b` 跟 `gpt-oss-120b`)，以及 `hybrid RRF` (Rule + LLM-120B)

| 策略 | Mean APFD | Median APFD | Median First-Fail Rank | Median TTFF (s) | LLM Fallback (of 36) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `original` | 0.4570 | 0.5292 | 356.5 | — | — |
| `rule` | 0.8999 | 0.9878 | 4.0 | 0.267s | — |
| `llm` (`gpt-oss-20b`) | 0.9318 | 0.9888 | 1.5 | 5.383s | 10/36 (含 3 次 no_candidates) |
| `llm` (`gpt-oss-120b`) | 0.9318 | 0.9922 | 1.5 | 6.984s | 3/36 (僅 no_candidates) |
| `hybrid RRF` (k=60) | 0.9263 | 0.9882 | 4.0 | — | — |

- Wilcoxon signed-rank test (n=12): `rule` / `llm_120b` / `rrf` 對 `original` 都是 `W/T/L = 11/1/0, p = 0.0010`；`llm_120b` 對 `rule` 是 `W/T/L = 3/5/4, p = 0.8125` (n=12 下未達統計顯著)
- `hybrid RRF` 把 `#04` 從 LLM 的 16 名救回第 1 名 (APFD `0.9784 → 0.9954`)，同時把 `#01` / `#02` 從 `128` / `212` 往前拉到 `31` / `41`，對 `rule` 的排名退步次數最少 (`W/T/L = 2/9/1`)
- `20B` 跟 `120B` 的 mean APFD 一樣 (`0.9318`)，token 省 21% (`95,080` vs `120,150`)，但有候選案例的 fallback 多了 7 次 (`7/33` vs `0/33`)
- 因為 TOMLKit 整套測試不到 1 秒就能跑完，加上 API 等待時間後 LLM 的 TTFF 反而比較慢。如果是單測很慢的 integration / E2E 測試套件會比較適合用 LLM 排序

詳細測試策略請看 [`docs/TEST_STRATEGY.md`](docs/TEST_STRATEGY.md)
