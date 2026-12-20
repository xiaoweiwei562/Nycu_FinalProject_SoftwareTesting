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
├── tests/                          # EP / BVA / fault injection / CLI / E2E (38 passed, 94% coverage)
└── benchmarks/                     # TOMLKit bug-fix commit 搜尋與比較實驗腳本
```

## TOMLKit 實驗結果摘要

從 `python-poetry/tomlkit` 挑了 12 個獨立的 bug-fix commit 做測試，確認修正版 `C` 全部通過、只把 `tomlkit/` 撤回 `C~1` 後有測試失敗
每個案例每組跑 3 次，LLM 用 Groq `openai/gpt-oss-120b` (`temperature=0.0`，最多送 120 個候選測試，回傳 `ordered_ids` 編號)

| 策略 | Mean APFD | Median APFD | Median First-Fail Rank | Median TTFF (s) | LLM Fallback |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `original` | 0.4570 | 0.5292 | 356.5 | — | — |
| `rule` | 0.8999 | 0.9878 | 4.0 | 0.267s | — |
| `llm` (`gpt-oss-120b`) | 0.9318 | 0.9922 | 1.5 | 6.984s | 0 / 33 |

- 在 `#01 cb9cb4c` 跟 `#02 ce90030` 兩個候選測試很多的案例裡，`rule` 分別排 128 跟 212，LLM 排到第 1 跟第 2 名，Top-5 ratio 從 0% 變成 100%
- `#07 2eacdcb` 只改了 1 行 function signature，沒有踩到 coverage line，工具直接走 `no_candidates` fallback 並跳過 LLM 呼叫
- 33 次呼叫共用 120,150 tokens，在 Groq free tier 花費 `$0`，按一般商業價格估計約 `$0.0312 USD`
- 因為 TOMLKit 整套測試不到 1 秒就能跑完，加上 API 等待時間後 LLM 的 TTFF 反而比較慢。如果是單測很慢的 integration / E2E 測試套件會比較適合用 LLM 排序

詳細測試策略請看 [`docs/TEST_STRATEGY.md`](docs/TEST_STRATEGY.md)
