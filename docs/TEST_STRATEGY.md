# Test Strategy Document

Group 29 / Category 4 (Testing Tool Development) / `rtp-tool`  
測試工具 `pytest` + `coverage.py` + GitHub Actions CI

## 1. Testing Scope

### 有測的部分 (In Scope)
- `rtp_tool.diff_parser`: 解析 `git diff -U0`，分類成 `code_change` / `non_code_only` / `no_change`，找出 base line number
- `rtp_tool.coverage_mapper`: 透過 pytest plugin 在每個測試呼叫 `cov.switch_context(item.nodeid)`，存成 per-test coverage JSON
- `rtp_tool.rule_prioritizer`: 依重疊的 changed lines 數量排序，同分照原本順序，缺資料時退回原順序
- `rtp_tool.llm_prioritizer`: 組裝不含失敗資訊的 prompt，支援 gemini / deepseek / groq / openai / mock，檢查回傳 JSON 跟 ID / 名稱白名單，出錯退回 rule 排序並寫 log
- `rtp_tool.pytest_runner`: 收集測試清單，照指定順序執行並記錄時間
- `rtp_tool.metrics`: 計算 `first_fail_rank`、`TTFF`、`top5_fault_ratio`、`APFD`、`missed_failures_in_candidates` 跟 median / range
- `rtp_tool.cli`: `build-coverage`、`prioritize`、`run`、`benchmark` 四個指令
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

## 3. Equivalence Partitioning (EP)

| 模組 | 等價類 | 輸入 | 預期結果 |
| :--- | :--- | :--- | :--- |
| `diff_parser` | EP1 | 有改到 `.py` 程式碼行 | `diff_category = "code_change"` |
| `diff_parser` | EP2 | 只改 `.md` 或 `.toml` | `diff_category = "non_code_only"` |
| `diff_parser` | EP3 | 空字串、空白或只有 chmod | `diff_category = "no_change"` |
| `rule_prioritizer` | EP4 | `coverage_map = None` | `fallback_used = True`，保留原順序 |
| `llm_prioritizer` | EP5 | 合法 JSON / 有 markdown fence / `ordered_ids` | 照 LLM 結果排前面，其餘自動補在後面 |
| `llm_prioritizer` | EP6 | 壞掉的 JSON / 幻覺名稱 / 越界 ID / 空陣列 | `fallback_used = True`，退回 rule 順序 |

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

## 5. Property-Based Testing (Hypothesis)

除了手寫 EP / BVA 之外，另用 `Hypothesis` 在 `tests/test_properties_hypothesis.py` 自動產生隨機輸入檢查不變量 (invariants):
- `diff_parser` 收到任意 Unicode 字串都不會 crash，且分類與行號恆合法
- `rule_prioritizer` 輸出永遠是完整排列 (不重複、不遺漏)，candidate 分數單調非遞增且固定排在最前面
- `metrics.compute_apfd` 結果恆在 `[0.0, 1.0]`，把失敗全移到最前面得到的 APFD 必定大於等於原本結果
- `hybrid_prioritizer.prioritize_by_rrf` 輸出永遠是完整排列，當 rule 跟 LLM 都把同一個測試排第 1 名時，融合結果一定維持第 1 名

## 6. Fault Injection & CI

- 模擬過的錯誤包含: malformed JSON、unknown test name、out-of-range ID、empty list、`requests.Timeout`、`requests.ConnectionError`、missing API key、unsupported provider
- GitHub Actions 設定在 `.github/workflows/ci.yml`，每次 push / PR 到 `main` 會在 Ubuntu Python 3.12 跑 `coverage run --source=rtp_tool -m pytest -v` 跟 `coverage report -m --fail-under=85`
- 目前結果: 45 passed, 0 failed，總 line coverage 94% (`rule_prioritizer.py` 100%, `hybrid_prioritizer.py` 100%, `metrics.py` 98%, `pytest_runner.py` 96%, `coverage_mapper.py` 95%, `diff_parser.py` 94%, `cli.py` 94%, `llm_prioritizer.py` 91%)
