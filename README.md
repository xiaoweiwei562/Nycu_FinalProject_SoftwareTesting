# LLM Assisted Regression Test Prioritization Tool (`rtp-tool`)

NYCU Software Testing 期末專題 / Group 29 / Category 4 (Testing Tool Development)

程式改完以後，先猜哪些測試最可能失敗，把它們排到最前面跑，讓你早一點知道程式壞了。

例子：TOMLKit 有 822 個測試。把其中一行的 `==` 改成 `!=`，照預設順序要跑到第 791 個才發現；先用 coverage 篩過再排，前 3 個就發現。

![示範案例的結果](docs/figures/fig10_demo_result.png)

## 怎麼做

1. 用 `git diff` 找出這次改了哪幾行
2. 查事先記錄的 coverage，挑出跑過這幾行的測試，叫做「候選」
3. 用下面其中一種排法決定候選的順序，其他測試照原本順序接在後面
4. 照順序跑 pytest，記下第幾個才發現

| 排法 (`--strategy`) | 怎麼排 | 用到 LLM |
| :--- | :--- | :---: |
| `original` | pytest 預設的順序 | 否 |
| `rule` | 跑過越多改動行的測試排越前面，同分照原本順序 | 否 |
| `additional` | 先照 `rule`，同分時先挑能多跑到新程式的測試 (文獻上的傳統方法) | 否 |
| `lexical` | 只比對測試名稱跟改動內容有幾個字一樣 | 否 |
| `llm` | 把改動內容跟測試名稱交給 LLM 重排，看不到測試結果。答案不能用就退回 `rule` | 是 |
| `rrf` | 把 `rule` 跟 `llm` 兩份名次合併 | 是 |

## 安裝

需要 Git 跟 Python 3.11 以上。

```bash
git clone https://github.com/xiaoweiwei562/Nycu_FinalProject_SoftwareTesting.git
cd Nycu_FinalProject_SoftwareTesting
pip install -e .
```

## How to run

### 1. 看示範 (不用 API key)

第一次要先下載 TOMLKit，之後不用網路：

```bash
git clone https://github.com/python-poetry/tomlkit.git benchmarks/repos/tomlkit
git -C benchmarks/repos/tomlkit checkout cb9cb4c
python benchmarks/live_demo.py
```

它會當場改壞 TOMLKit 的一行，用五種排法各跑一次 822 個測試，印出第幾個才發現，最後把程式還原。大約半分鐘。加上 `--ask-claude` 會現場問 Claude (要有已經登入的 Claude Code)。

### 2. 用在自己的專案

```bash
# 改程式之前: 記錄每個測試跑過哪幾行
rtp-tool build-coverage --repo /path/to/project --source-dir 程式資料夾 --output cov.json

# 改完程式之後: 照新的順序跑測試
rtp-tool run --repo /path/to/project --strategy rule --coverage-map cov.json --output result.json
```

- `prioritize` 只列出順序，不跑測試；`benchmark --runs 3` 會重複跑幾次取中位數
- 要傳參數給 pytest 用 `--pytest-args`。例如 TOMLKit 的 `tests/test_toml_tests.py` 需要另外下載的資料，要寫 `--pytest-args "--ignore=tests/test_toml_tests.py"`
- exit code 跟 pytest 一樣好判斷：`0` 全部通過、`1` 有測試失敗、`2` 工具沒辦法執行 (例如 import 失敗、coverage 檔不存在)
- 預設跟 `HEAD` 比，所以還沒 commit 的改動都算。要跟別的版本比用 `--base-ref`

### 3. 用 LLM 排

先設定環境變數 `GROQ_API_KEY`、`GEMINI_API_KEY`、`DEEPSEEK_API_KEY` 或 `OPENAI_API_KEY`，再選 `--provider`：

```bash
rtp-tool run --repo /path/to/project --strategy llm --provider groq --coverage-map cov.json

# 不用 API key，改用已經登入的 Claude Code
rtp-tool run --repo /path/to/project --strategy llm --provider claude_cli --model claude-sonnet-5-5 --coverage-map cov.json
```

每次呼叫的題目、回答、token 數都會存成紀錄檔，key 不會寫進去。候選不超過 15 個時會附上測試的程式碼 (實驗時這個功能沒有生效，見下面的限制)。

### 4. 跑工具自己的測試

```bash
coverage run --source=rtp_tool -m pytest -q
coverage report -m
```

目前是 175 個測試全部通過，line coverage 98%。測試怎麼設計請看 [`docs/TEST_STRATEGY.md`](docs/TEST_STRATEGY.md)。

## 實驗結果

平均分數是 APFD，從 0 到 1，越高代表越早發現。

| | 原本順序 | `rule` | `additional` | `lexical` | gpt-oss-120b | Claude Sonnet 5.5 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Study 1: TOMLKit 的 12 個歷史 commit | 0.46 | 0.90 | 0.90 | 0.92 | 0.93 | 0.94 |
| Study 2: 33 個改壞一行的案例 | 0.371 | 0.964 | 0.973 | 0.967 | 0.971 | 0.972 |

- 光用 coverage 篩選，平均分數就從 0.46 升到 0.90 (Study 1)、從 0.37 升到 0.96 (Study 2)，不用花錢
- Study 1 的 60 個失敗測試全部是跟修正一起寫的，名稱就是線索，所以 LLM 的領先大半靠名稱，只比對名稱的 `lexical` 也有 0.92
- Study 2 只用原本就在的測試。Claude 對 `rule` 是 18 勝 11 平 4 負 (p = 0.006，校正後 0.07)，有跡象，還不能下定論；對不用 LLM 的 `additional` 是 16 勝 11 平 6 負 (p = 0.15)，分不出高下
- 問 LLM 每次要多等大約 5 到 11 秒，TOMLKit 整套測試 1 到 2 秒就跑完，這種專案直接全部跑完就好

![Study 1](docs/figures/fig6_study1_ranks.png)

![Study 2](docs/figures/fig7_study2_positions.png)

完整的統計在 [`benchmarks/results/validity_summary.json`](benchmarks/results/validity_summary.json)。GitHub Actions 每次都會重跑 3 個案例的 15 種順序，跟存下來的結果比對。

### 限制

- 只有一個專案，測試又小又快；測試要跑很久的專案會不會划算，這次沒有量
- Study 2 每次只改一行，比真實的錯簡單
- 沒有直接跟 pytest-testmon 這類現成的工具比
- 實驗時 LLM 看不到測試的程式碼。附上程式碼的功能當時因為路徑不對沒有生效，後來才修好，所以重跑實驗的腳本預設不附 (要附加上 `--with-test-source`)
- 案例 #07 跟 mut_20 改的是函式的預設參數，實驗當時找不到候選。後來 `rtp-tool` 指令已經補上處理 (改用整個函式找測試)，實驗腳本維持原樣，所以數字沒有變
- Claude 跟 `additional` 是看過前面的結果之後才加的，要用新的案例再確認一次

## 重跑實驗

先照上面的步驟下載 TOMLKit，統計還需要 `pip install -e ".[analysis]"`。

```bash
# 快速確認: 用存下來的順序重跑 3 個案例，跟報告的結果比對 (不用 API key)
python benchmarks/replay_check.py

# Study 1
python benchmarks/run_benchmark.py --strategies original rule llm --provider groq --model openai/gpt-oss-120b --runs 3
python benchmarks/run_benchmark.py --strategies lexical --runs 3
python benchmarks/run_benchmark.py --strategies additional --runs 3
python benchmarks/run_benchmark.py --strategies llm --provider groq --model openai/gpt-oss-20b --runs 3 --out-dir benchmarks/results/model_20b
python benchmarks/run_benchmark.py --strategies llm --provider claude_cli --model claude-sonnet-5-5 --timeout 120 --out-dir benchmarks/results/model_claude

# Study 2
python benchmarks/run_mutation_study.py discover --seed 29 --target 40
python benchmarks/run_mutation_study.py prepare
python benchmarks/run_mutation_study.py llm --tag 120b --model openai/gpt-oss-120b
python benchmarks/run_mutation_study.py llm --tag 20b --model openai/gpt-oss-20b
python benchmarks/run_mutation_study.py llm --tag claude --provider claude_cli --model claude-sonnet-5-5 --limit 40 --workers 4 --timeout 120
python benchmarks/run_mutation_study.py execute --llm-tags 120b 20b claude --limit 33
python benchmarks/run_mutation_study.py execute --llm-tags claude --limit 40 --out-name mutation_summary_claude40
python benchmarks/run_mutation_study.py baseline

# 統計、圖表、故意改壞工具自己
python benchmarks/analyze_validity.py
python benchmarks/analyze_stats_and_rrf.py  # 要用 Study 1 的 LLM 原始回答 (沒有放上 GitHub)，先重跑 gpt-oss-120b 那一行
python benchmarks/generate_charts.py
python benchmarks/generate_validity_charts.py
python benchmarks/self_mutation_score.py --final --workers 8
python benchmarks/self_mutation_score.py --boundary --workers 8
```

## 專案結構

```text
├── .github/workflows/ci.yml       # 每次上傳: 跑全部測試 + 重跑 3 個實驗案例
├── docs/
│   ├── TEST_STRATEGY.md           # 風險、等價類、邊界值、測試案例設計、錯誤模擬、mutation testing、修好的 28 個 bug
│   ├── figures/                   # 圖表
│   └── sample_audit_logs/         # 4 份 LLM 呼叫紀錄 (沒有 key)
├── src/rtp_tool/
│   ├── cli.py                     # 四個指令
│   ├── diff_parser.py             # 讀 git diff，找出改了哪幾行
│   ├── coverage_mapper.py         # 記錄每個測試跑過哪幾行
│   ├── function_fallback.py       # 改到的行沒有測試跑過時，改用整個函式找
│   ├── rule_prioritizer.py        # rule
│   ├── additional_prioritizer.py  # additional (對照組)
│   ├── lexical_prioritizer.py     # lexical (對照組)
│   ├── llm_prioritizer.py         # llm: 組題目、呼叫、檢查回答、退回 rule、存紀錄
│   ├── hybrid_prioritizer.py      # rrf
│   ├── pytest_runner.py           # 照順序跑 pytest 並計時
│   ├── metrics.py                 # 第幾個才發現、APFD、TTFF
│   └── mutation.py                # 產生改壞一行的版本
├── tests/                         # 175 個測試
└── benchmarks/                    # 示範、兩個實驗、統計、圖表
```
