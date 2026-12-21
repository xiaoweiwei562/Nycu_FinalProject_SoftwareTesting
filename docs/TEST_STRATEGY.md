# Test Strategy Document

Group 29 / Category 4 (Testing Tool Development) / `rtp-tool`  
測試工具 `pytest` + `coverage.py` + `Hypothesis` + 自寫的 mutation testing + GitHub Actions CI

## 1. Testing Scope

### 有測的部分 (In Scope)
- `rtp_tool.diff_parser`: 解析 `git diff -U0`，分類成 `code_change` / `non_code_only` / `no_change`，找出 base line number
- `rtp_tool.coverage_mapper`: 透過 pytest plugin 在每個測試呼叫 `cov.switch_context(item.nodeid)`，存成 per-test coverage JSON
- `rtp_tool.rule_prioritizer`: 依重疊的 changed lines 數量排序，同分照原本順序，缺資料時退回原順序
- `rtp_tool.lexical_prioritizer`: 不呼叫 LLM 的對照組，只看 `git diff` 識別字跟測試名稱重疊幾個 token 來排 candidate，同分照 rule 順序，0 候選退回 rule
- `rtp_tool.hybrid_prioritizer`: 用 Reciprocal Rank Fusion 把 rule 跟 LLM 兩份排名合併，LLM 退回時直接用 rule
- `rtp_tool.mutation`: 產生單行 mutant (比較運算子 / `and` `or` / `+` `-` / 布林與整數常數 / 拿掉 `not`)，用來在 Study 2 植入只有舊測試抓得到的 regression
- `rtp_tool.llm_prioritizer`: 組裝不含失敗資訊的 prompt，支援 gemini / deepseek / groq / openai / claude_cli (透過 Claude Code CLI print mode) / mock，檢查回傳 JSON 跟 ID / 名稱白名單，出錯退回 rule 排序並寫 log
- `rtp_tool.pytest_runner`: 收集測試清單，照指定順序執行並記錄時間
- `rtp_tool.metrics`: 計算 `first_fail_rank`、`TTFF`、`top5_fault_ratio`、`APFD`、`missed_failures_in_candidates` 跟 median / range
- `rtp_tool.cli`: `build-coverage`、`prioritize`、`run`、`benchmark` 四個指令，`--strategy` 可選 `original` / `rule` / `lexical` / `llm` / `rrf`
- E2E 整合測試: 建一個暫時的 git repo，跑完 baseline coverage → 改壞程式 → 執行 `original` / `rule` / `llm (mock)` 流程

### 不放進 CI 的部分 (Out of Scope)
- CI 上不直接打真實付費 LLM API，避免放 API key 跟 rate limit 影響穩定性，改用 mock 跟 HTTP stub 測協定和 fallback
- 不測 TOMLKit 本身的功能對不對，只確認選來的 bug-fix commit 滿足「修正後全過、撤回後失敗」

## 2. Risk Assessment

| ID | 風險 | 影響 | 機率 | 處理方式 |
| :--- | :--- | :---: | :---: | :--- |
| R1 | LLM 編出不存在的測試名稱 | High | High | 用 `ordered_ids` (1..N) 跟 `ordered_tests` 白名單檢查，出現未知項目就退回 rule 排序 |
| R2 | LLM 回傳格式不是 JSON 或空清單 | High | Med | 開 JSON mode，去掉 code fence 後用 `json.loads` 檢查型別，失敗就 fallback |
| R3 | API timeout、429、413 或 5xx | High | Med | prompt 上限 120 個候選，設 timeout 跟 429 retry，還是失敗就改用 rule 排序 |
| R4 | 缺 coverage map 或只改了文件檔 | Med | Med | 明確判斷 `missing_coverage_map`、`non_code_only`、`no_change`、`no_candidates`，退回原順序並跳過 LLM |
| R5 | coverage 沒區分 parametrized test ID | High | Med | 寫小型 pytest plugin 切換 context 到完整 `item.nodeid` |
| R6 | 測試失敗結果不小心塞進 prompt | Critical | Low | `build_prompt` 函式不收執行結果物件，單元測試確認 prompt 裡沒有 `FAILED` |
| R7 | LLM 的提升其實只是測試名稱剛好對上 diff | High | High | 加 `lexical` 對照組 (同樣輸入但只做字串比對)，並用 mutant 植入的 regression 只讓舊測試去抓 |
| R8 | line coverage 很高但測試其實抓不到錯 | High | Med | 對工具自己跑 mutation testing (第 7 節)，針對存活的 mutant 補測試 |
| R9 | mutant 套用到錯的位置或改壞語法 | High | Low | `apply_mutant` 先比對原文字，不符就 `ValueError`；產生後一律重新 `ast.parse`，實驗結束還原檔案 |
| R10 | 跑實驗時把額度用完 (429 / CLI 用量上限) 誤記成模型 fallback | High | Med | `run_mutation_study.py` 遇到這類錯誤會等待後重送，不寫進結果 |

## 3. Equivalence Partitioning (EP)

| 模組 | 等價類 | 輸入 | 預期結果 |
| :--- | :--- | :--- | :--- |
| `diff_parser` | EP1 | 有改到 `.py` 程式碼行 | `diff_category = "code_change"` |
| `diff_parser` | EP2 | 只改 `.md` 或 `.toml` | `diff_category = "non_code_only"` |
| `diff_parser` | EP3 | 空字串、空白或只有 chmod | `diff_category = "no_change"` |
| `rule_prioritizer` | EP4 | `coverage_map = None` | `fallback_used = True`，保留原順序 |
| `llm_prioritizer` | EP5 | 合法 JSON / 有 markdown fence / `ordered_ids` | 照 LLM 結果排前面，其餘自動補在後面 |
| `llm_prioritizer` | EP6 | 壞掉的 JSON / 幻覺名稱 / 越界 ID / 空陣列 | `fallback_used = True`，退回 rule 順序 |
| `lexical_prioritizer` | EP7 | 測試名稱有 / 沒有跟 diff 共用 token | 有共用的排前面 / 完全照 rule 順序 |
| `mutation` | EP8 | 六種 operator 各一行 (`CMP` / `BOOL` / `ARITH` / `CONST_BOOL` / `CONST_INT` / `NOT_DROP`) | 每種都產生對應替換，且只改到那一行 |
| `mutation` | EP9 | 鏈式比較、跨行運算式、含非 ASCII 字元的行、括號包住的運算元 | 不產生 mutant (位置算不準就跳過) |

## 4. Boundary Value Analysis (BVA)

| 項目 | 邊界值 | 預期行為 | 測試函式 |
| :--- | :---: | :--- | :--- |
| 改動 `.py` 行數 | `0` | 分類為 `no_change` 或 `non_code_only` | `test_ep_no_change_empty_string` |
| 改動 `.py` 行數 | `1` | 正確記下那 1 行 | `test_bva_single_changed_code_line` |
| 純新增 hunk | `old_start=0, old_count=0` | 對應到鄰近的 `max(1, 0) = 1` | `test_bva_pure_addition_maps_to_adjacent_base_line` |
| candidate tests 數量 | `0` | 退回原順序並跳過 LLM 呼叫 | `test_bva_zero_candidates` |
| candidate tests 數量 | `1` | 把那個測試放第 1 個 | `test_bva_single_candidate_moves_to_front` |
| 同分排序 | `score_A == score_B` | 保留原本收集順序 | `test_multiple_candidates_descending_overlap_and_stable_tiebreak` |
| 候選超過上限 | `N = 151 > max_count` | 保留前一半 rule 順序，另一半依 diff 關鍵字補進來 | `test_select_prompt_candidates_promotes_lexical_matches` |
| APFD 分母 | `n=0` 或 `m=0` | 回傳 `None`，不會除以零 | `test_compute_apfd_exact_formula` |
| Top-5 邊界 | 失敗在第 `5` / `6` 名 | 第 5 名算進 Top-5，第 6 名不算 | `test_top5_ratio_is_not_symmetric_around_rank_five` |
| `lexical` 候選數 | `0` / `1` | 退回 rule 順序 / 該測試留在第 1 個 | `test_bva_zero_candidates_falls_back_to_rule_order`、`test_bva_single_candidate_stays_first` |
| mutant 來源 | 空字串 / 沒有可換的運算子 / 語法錯誤 / 第 `1` 行 | 回傳空清單 (前三種) / 第 1 行可以正常套用 | `test_bva_empty_source_has_no_mutants` 等 3 個、`test_not_without_space_is_skipped_and_first_line_can_be_mutated` |
| mutant 行號 | 超出檔案行數 / 原文字對不上 | `ValueError`，不會改到別的地方 | `test_fault_apply_rejects_stale_or_out_of_range_mutant` |

## 5. Property-Based Testing (Hypothesis)

除了手寫 EP / BVA 之外，另用 `Hypothesis` 在 `tests/test_properties_hypothesis.py` 自動產生隨機輸入檢查不變量 (invariants):
- `diff_parser` 收到任意 Unicode 字串都不會 crash，且分類與行號恆合法
- `rule_prioritizer` 輸出永遠是完整排列 (不重複、不遺漏)，candidate 分數單調非遞增且固定排在最前面
- `metrics.compute_apfd` 結果恆在 `[0.0, 1.0]`，把失敗全移到最前面得到的 APFD 必定大於等於原本結果
- `hybrid_prioritizer.prioritize_by_rrf` 輸出永遠是完整排列，當 rule 跟 LLM 都把同一個測試排第 1 名時，融合結果一定維持第 1 名
- `lexical_prioritizer.prioritize_by_lexical` 輸出永遠是完整排列，candidate 還是排在最前面，重疊分數單調非遞增 (`tests/test_lexical_prioritizer.py`)
- `mutation.generate_mutants` 產生的每個 mutant 套用後都還能 `ast.parse`，而且剛好只改到 1 行、行數不變 (`tests/test_mutation.py`)

## 6. Fault Injection & CI

- 模擬過的錯誤包含: malformed JSON、unknown test name、out-of-range ID、empty list、`requests.Timeout`、`requests.ConnectionError`、missing API key、unsupported provider，以及 `claude_cli` 的 CLI 回報錯誤 (例如用量上限)、輸出不是 JSON、`subprocess.TimeoutExpired`、找不到執行檔 (`tests/test_claude_cli_provider.py`，用 stub 取代 `subprocess.run`，CI 不會真的啟動 CLI)
- GitHub Actions 設定在 `.github/workflows/ci.yml`，每次 push / PR 到 `main` 會在 Ubuntu Python 3.12 跑 `coverage run --source=rtp_tool -m pytest -v` 跟 `coverage report -m --fail-under=85`
- 目前結果: 94 passed, 0 failed，總 line coverage 95% (`rule_prioritizer.py` 100%, `lexical_prioritizer.py` 100%, `hybrid_prioritizer.py` 100%, `diff_parser.py` 100%, `metrics.py` 98%, `cli.py` 98%, `pytest_runner.py` 96%, `coverage_mapper.py` 95%, `mutation.py` 95%, `llm_prioritizer.py` 92%)

## 7. Mutation Testing (測工具自己的測試)

line coverage 只代表那一行有被執行，不代表改壞了測試會發現。所以用 `rtp_tool.mutation` 對工具自己的 6 個核心模組產生 181 個單行 mutant，每個 mutant 跑對應的單元測試，測試還全過就算存活 (`benchmarks/self_mutation_score.py`，在暫存資料夾的副本上改，不動工作目錄)。呼叫 LLM、跑 pytest 跟 CLI 的模組 (`llm_prioritizer.py`、`pytest_runner.py`、`coverage_mapper.py`、`cli.py`) 沒有納入

| 模組 | Mutants | 補測試前 killed | 補測試後 killed |
| :--- | :---: | :---: | :---: |
| `rule_prioritizer.py` | 25 | 15 (60%) | 21 (84%) |
| `lexical_prioritizer.py` | 11 | 5 (45%) | 8 (73%) |
| `hybrid_prioritizer.py` | 20 | 8 (40%) | 18 (90%) |
| `metrics.py` | 20 | 12 (60%) | 20 (100%) |
| `diff_parser.py` | 34 | 23 (68%) | 31 (91%) |
| `mutation.py` | 71 | 70 (99%) | 71 (100%) |
| **TOTAL** | **181** | **133 (73.5%)** | **169 (93.4%)** |

- 補測試前的 mutation score 只有 73.5%，但這些模組的 line coverage 都在 94% 以上
- 存活的 mutant 裡有真的漏洞。`metrics.py` 把 Top-5 判斷的 `r <= 5` 改成 `r > 5`、把 missed failures 的 `not in` 改成 `in`，原本的測試都沒發現，因為測試資料的失敗剛好排在第 2 跟第 6 名，條件反過來算出來的數字一樣
- `diff_parser.py` 處理新檔案 (`/dev/null`) 的分支、`get_git_diff()` 的 `base_ref` / `target_ref` 組合，原本也沒有單元測試直接檢查
- 針對存活的 mutant 補了 11 個測試 (`tests/test_mutation_survivors.py`) 後是 93.4%
- 剩下 12 個存活的 mutant 只改到計時數字四捨五入的位數 (`round(..., 6)` 改成 `7`)、顯示用的字數上限、沒有對應 hunk 時的預設值，呼叫端觀察不到差別
- 「補測試前」的定義是不跑 `tests/test_mutation_survivors.py`。重現方式: `python benchmarks/self_mutation_score.py --baseline` (補測試前) 跟 `python benchmarks/self_mutation_score.py` (補測試後)
