# Test Strategy Document — LLM Assisted Regression Test Prioritization Tool

**組別**：Group 29（Category 4：Testing Tool Development）  
**版本**：v1.0  
**測試框架**：`pytest` + `coverage.py` + GitHub Actions CI

---

## 1. Testing Scope（測試範圍）

### 納入測試（In Scope）
- `rtp_tool.diff_parser`：統一差異（`git diff -U0`）解析、改動類型分類、基準行號對應（含純新增/純刪除）。
- `rtp_tool.coverage_mapper`：每測試覆蓋行數追蹤（pytest plugin + `coverage.switch_context(item.nodeid)`）、JSON 序列化/載入。
- `rtp_tool.rule_prioritizer`：重疊改動行數計分、同分穩定排序、缺資料退回機制。
- `rtp_tool.llm_prioritizer`：Prompt 組裝（確保**絕不含失敗結果**）、多 Provider 介面（Gemini / DeepSeek / OpenAI 相容 / Mock）、JSON 與名稱幻覺驗證、逾時/HTTP 錯誤退回規則排序、稽核日誌保存。
- `rtp_tool.pytest_runner`：測試清單收集、指定順序重排執行、累計時間量測。
- `rtp_tool.metrics`：`first_fail_rank`、`TTFF`、`top5_fault_ratio`、`APFD`、`missed_failures_in_candidates` 及中位數/範圍彙總。
- `rtp_tool.cli`：`build-coverage`、`prioritize`、`run`、`benchmark` 四個子命令。
- 端對端整合測試（臨時 Git repo 模擬完整基線 → 覆蓋率收集 → 注入回歸缺陷 → 三組排序與執行驗證）。

### 不納入自動化單元測試（Out of Scope）
- 即時付費 LLM API 網路呼叫（CI 環境不保存 API Key；改以 `unittest.mock` 與 Mock adapter 驗證協定與容錯，真實 LLM 評估於 `benchmarks/` 獨立進行）。
- 目標專案 TOMLKit 本身的內部正確性（我們僅驗證「修正後全通、撤回後失敗」作為基準前提）。

---

## 2. Risk Assessment（風險評估）

| 風險編號 | 風險描述 | 影響程度 | 發生機率 | 緩解策略（Mitigation） |
| :--- | :--- | :---: | :---: | :--- |
| **R1** | LLM 幻覺產生不存在的測試名稱，導致重排遺漏或執行崩潰 | High | High | 白名單嚴格比對 `allowed_candidates`；出現任何未知名稱立即拒絕並退回規則排序。 |
| **R2** | LLM 回覆非 JSON、夾雜 Markdown 圍欄或空陣列 | High | Medium | 剝離 code fence 後以 `json.loads` 驗證型別與非空性；失敗自動退回規則排序並紀錄原因。 |
| **R3** | LLM API 逾時或 HTTP 5xx/斷線拖垮開發流程 | High | Medium | 強制 `timeout_sec`（預設 30 秒），捕捉 `requests.Timeout` / `RequestException` 自動退回規則排序。 |
| **R4** | 缺失覆蓋率紀錄或改動僅為文件檔時工具誤報錯誤 | Medium | Medium | 顯式偵測 `missing_coverage_map`、`non_code_only`、`no_change`、`no_candidates`，退回原始順序。 |
| **R5** | 覆蓋率映射忽略參數化測試 ID，造成候選遺漏 | High | Medium | 自行實作 pytest plugin 呼叫 `cov.switch_context(item.nodeid)`，確保精確對應完整 nodeid。 |
| **R6** | 基準實驗發生資料洩漏（將失敗結果餵給 LLM） | Critical | Low | `build_prompt` 簽名結構上完全不接受執行結果物件；單元測試驗證 prompt 不含 `FAILED`。 |

---

## 3. Equivalence Partitioning（等價類劃分, EP）

| 模組 | 輸入等價類 | 預期行為 / 分類結果 | 對應測試 |
| :--- | :--- | :--- | :--- |
| `diff_parser` | EP1：含 `.py` 程式碼行改動 | `diff_category = "code_change"` | `test_bva_single_changed_code_line` |
| `diff_parser` | EP2：僅含 `.md` / `.toml` 等非程式檔改動 | `diff_category = "non_code_only"`，不觸發排序 | `test_ep_non_code_only_markdown_and_toml` |
| `diff_parser` | EP3：空字串、純空白或僅 `chmod` 無 hunk | `diff_category = "no_change"` | `test_ep_no_change_*`, `test_py_chmod_*` |
| `rule_prioritizer` | EP4：無覆蓋紀錄 (`coverage_map = None`) | `fallback_used = True`，保留原順序 | `test_fallback_when_coverage_map_missing` |
| `llm_prioritizer` | EP5：合法 JSON / 含 markdown code fence | 依 LLM 順序重排，補齊未列測試 | `test_valid_json_*`, `test_markdown_fenced_*` |
| `llm_prioritizer` | EP6：格式錯誤 / 幻覺名稱 / 空陣列 | `fallback_used = True`，退回規則順序 | `test_fault_*` |

---

## 4. Boundary Value Analysis（邊界值分析, BVA）

| 參數 / 條件 | 邊界值 | 預期行為 | 對應測試 |
| :--- | :---: | :--- | :--- |
| 改動 `.py` 程式碼行數 | `0` | `no_change` 或 `non_code_only`，退回原順序 | `test_ep_no_change_empty_string` |
| 改動 `.py` 程式碼行數 | `1` | 精確記錄該單行，篩選覆蓋此行的測試 | `test_bva_single_changed_code_line` |
| 改動 `.py` 程式碼行數 | 多行 / 多檔 | 聯集跨檔計數並排序 | `test_bva_multiple_lines_and_multiple_files` |
| 純新增 hunk (`old_count=0`) | `start=0` | 映射至相鄰基準行 `max(1, 0) = 1` | `test_bva_pure_addition_maps_to_adjacent_base_line` |
| 候選測試數量 | `0` | 退回原順序，且跳過 LLM 呼叫節省費用 | `test_bva_zero_candidates`, `test_no_candidates_skips_llm_call` |
| 候選測試數量 | `1` | 該測試移至排名 1，其餘維持原序 | `test_bva_single_candidate_moves_to_front` |
| 候選測試同分 | `score_A == score_B` | 維持原收集順序（stable tie-break） | `test_multiple_candidates_descending_overlap_and_stable_tiebreak` |
| APFD 分母邊界 | `n=0` 或 `m=0` | 回傳 `None`（不發生除以零） | `test_compute_apfd_exact_formula` |

---

## 5. Fault Injection & Automation（錯誤注入與自動化 CI）

- **Fault Injection（模擬故障）**：
  - Malformed JSON (`"{not valid json"`) → fallback
  - Hallucinated nodeid (`"tests/test_fake.py::test_ghost"`) → fallback
  - Empty `ordered_tests` (`[]`) → fallback
  - Network Timeout (`requests.Timeout`) → fallback
  - HTTP / Connection Error (`requests.ConnectionError`) → fallback
  - Missing API Key / Unsupported Provider → fallback
- **Automation（GitHub Actions CI）**：
  - 設定檔：[`.github/workflows/ci.yml`](../.github/workflows/ci.yml)
  - 觸發時機：`push` / `pull_request` 至 `main`
  - 執行項目：Python 3.12 安裝套件 → `coverage run --source=rtp_tool -m pytest -v` → `coverage report --fail-under=85`
- **當前測試成果**：**34 passed, 0 failed**，總行覆蓋率 **94%**（`rule_prioritizer.py` 100%、`metrics.py` 98%、`pytest_runner.py` 96%、`coverage_mapper.py` 95%、`diff_parser.py` 94%、`cli.py` 94%、`llm_prioritizer.py` 93%）。
