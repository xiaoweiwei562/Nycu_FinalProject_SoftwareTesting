# Test Strategy Document

Group 29 / Category 4 (Testing Tool Development) / `rtp-tool`

這份文件測的是工具自己。工具如果有 bug，實驗結果就不能相信。使用的工具是 `pytest`、`coverage.py`、`Hypothesis`、自己寫的 mutation testing 跟 GitHub Actions。

## 1. Testing Scope

| | 內容 | 怎麼測 |
| :--- | :--- | :--- |
| 有測 | 解析改動、記錄 coverage、六種排法、檢查 LLM 的回答、照順序執行、算分數、四個指令 | 單元測試、隨機輸入、錯誤模擬、整條流程跑一次，再故意改壞工具看測試有沒有發現 |
| 沒有測 | 在 CI 上呼叫真的 LLM；TOMLKit 自己的功能對不對 | CI 不放 API key，改用假的回應。TOMLKit 只確認原版全部通過、改壞後會失敗 |

通過的標準有三個：測試全部通過、line coverage 不低於 85%、3 個實驗案例重跑的名次跟存下來的一樣。每次上傳都由 CI 檢查。

## 2. Risk Assessment

| 風險 | 影響 | 處理方式 |
| :--- | :---: | :--- |
| 工具沒有真的跑到測試，卻回報「沒有失敗」 | Critical | import 失敗、參數打錯、coverage 是空的，都直接停下來報錯；有測試失敗時 exit code 是 1，跟 pytest 一樣 |
| 測試結果漏進給 LLM 的內容 | Critical | `build_prompt()` 不接收執行結果；444 份呼叫紀錄 (含 30 份被限速後重問的) 全部檢查過，題目裡沒有測試結果 |
| API key 外洩 | Critical | key 只放在 HTTP 標頭，錯誤訊息跟紀錄檔都會把它遮掉 |
| LLM 編出不存在的測試 | High | 只讓它回答編號 1 到 N，超出範圍就退回 rule 的順序 |
| LLM 回答壞掉、逾時、被限速 | High | 檢查 JSON；被限速 (429) 最多重試 2 次；還是失敗就退回 rule，不會當掉 |
| 改到的行沒有任何測試跑過 | High | 改用整個函式找測試；還是沒有就照原本順序全部跑 |
| LLM 的進步其實只是名稱剛好對上 | High | 加對照組 `lexical`，並另外做 Study 2 |
| 測試很多、coverage 很高，但抓不到錯 | High | Mutation testing：故意改壞工具，看測試會不會失敗 |
| 改壞程式時改到錯的地方，或忘記還原 | High | 先比對原本的文字，不符就停；不管成功或失敗，結束時一定還原 |

## 3. Equivalence Partitioning (EP)

每一類至少測一個。

| 輸入 | 類別 → 預期行為 | 測試檔 |
| :--- | :--- | :--- |
| 改動內容 | 有改程式 → 找候選並排序；只改文件或設定、沒有改 → 照原本順序；只有改檔名 → 當成有改，挑出跑過它的測試；檔名有中文、跨很多檔案 → 每個檔案的行號都要對 | `test_diff_parser_ep_bva.py`、`test_bug_regressions.py`、`test_loud_failures.py` |
| coverage 紀錄 | 有 → 用來找候選；沒有給 → 照原本順序；檔案不存在、記錄時是空的 → 停下來報錯；跟現在的版本對不上 → 印出警告，照常排序 | `test_rule_prioritizer_bva.py`、`test_loud_failures.py`、`test_bug_regressions.py` |
| 改到的那一行 | 有測試跑過 → 那些測試是候選；沒有測試跑過，但在函式裡 (預設參數、decorator、註解) → 跑過整個函式的測試是候選；在函式外面 → 照原本順序 | `test_function_fallback.py` |
| LLM 的回答 | 正確的 JSON、包在 markdown 裡 → 接受；壞掉的 JSON、空的、編號超出範圍、編號不是整數 → 退回 rule 的順序 | `test_llm_prioritizer_faults.py`、`test_prompt_and_reply.py` |
| 測試的結果 | 通過 → 不算失敗；測試本體、收尾 (teardown)、其中一個 subtest 失敗 → 算 1 個失敗；連 import 都失敗 → 停下來報錯，不會回報 0 個失敗 | `test_loud_failures.py` |
| 測試名稱 | 跟改動內容有共同的字 → `lexical` 排前面；沒有共同的字 → 排後面，照 `rule` 的順序 | `test_lexical_prioritizer.py` |
| 要改壞的程式 | 六種運算子各一行 → 各產生一個只改一行的版本；位置算不準的寫法 → 跳過不改 | `test_mutation.py` |

## 4. Boundary Value Analysis (BVA)

每個上限都測剛好在上限跟多 1 個的情況。

| 界線 | 測了哪些值 | 預期行為 | 測試函式 |
| :--- | :--- | :--- | :--- |
| 給 LLM 看的候選上限 120 | 119、120、121 | 120 個以內照順序全部給；121 個時只給 120 個，留下名稱相符的 | `test_up_to_120_candidates_are_all_sent_in_rule_order`、`test_with_121_candidates_one_is_left_out_and_the_matching_name_is_kept` |
| 附上測試程式碼的上限 15 | 15、16 | 15 個候選以內才附上 | `test_test_source_is_attached_up_to_15_candidates` |
| LLM 回答的編號 1 到 N | 0、1、N、N+1 | 1 跟 N 接受；0 跟 N+1 拒絕，退回 rule | `test_first_and_last_id_are_accepted_with_their_reasons`、`test_ids_just_outside_the_list_are_rejected` |
| 候選測試的數量 | 0、1 | 0 個照原本順序，不呼叫 LLM；1 個就排第 1 | `test_bva_zero_candidates`、`test_bva_single_candidate_moves_to_front` |
| 改動的行數 | 0、1、多行多檔案 | 0 行視為沒有改；其他逐行記下 | `test_ep_no_change_empty_string`、`test_bva_single_changed_code_line`、`test_bva_multiple_lines_and_multiple_files` |
| 「前 5 名」的界線 | 第 5 名、第 6 名 | 第 5 名算在內，第 6 名不算 | `test_top5_ratio_is_not_symmetric_around_rank_five` |
| APFD 的極端情況 | 0 個測試、0 個失敗、失敗在第 1 個或最後 1 個 | 前兩種沒有分數；10 個測試時是 0.95 跟 0.05 | `test_apfd_at_the_best_and_worst_possible_position`、`test_a_run_without_any_failure_has_no_rank_and_no_apfd` |
| 函式的範圍 | 第一行、最後一行、上下各多一行 | 範圍內才會用整個函式找測試 | `test_bva_first_and_last_line_of_a_function_and_the_lines_next_to_it` |
| 要改壞的行號 | 0、最後一行、最後一行 + 1 | 只接受檔案裡真的有的行 | `test_mutant_can_change_the_last_line_but_not_the_one_after` |
| 長度上限：名稱 85、改動內容 3000、測試程式碼 250 個字元 | 剛好在上限、多 1 個字元 | 超過才截短 | `test_long_names_are_shortened_only_beyond_85_characters`、`test_test_source_and_diff_are_cut_only_when_longer_than_the_limit` |

## 5. Test Case Design

每個測試案例都有固定的輸入跟預期結果，下面是五個例子。

| 測試函式 | 輸入 | 預期結果 | 方法 |
| :--- | :--- | :--- | :--- |
| `test_with_121_candidates_one_is_left_out_and_the_matching_name_is_kept` | 121 個候選，最後一個的名稱跟改動相符 | 只送 120 個：前 60 個照 rule，名稱相符的留下 | BVA |
| `test_ids_just_outside_the_list_are_rejected` | 有 3 個候選，LLM 回答編號 0 或 4 | 拒絕這個回答 | BVA |
| `test_non_ascii_file_name_is_matched_to_the_right_file` | 同時改 `alpha.py` 第 2 行跟 `測試.py` 第 3 行 | 兩個檔案的行號都對到自己 | EP |
| `test_import_error_is_reported_and_not_shown_as_zero_failures` | 把函式改名，讓測試沒辦法 import | 印出原因，exit code 是 2 | EP |
| `test_empty_openai_reply_falls_back_to_rule` | LLM 回傳空的內容 | 照 rule 的順序，不會當掉 | Fault injection |

## 6. Property-Based Testing (Hypothesis)

11 項規則，每項自動產生 60 到 200 組隨機輸入：

- 任何文字都不會讓 `diff_parser` 當掉；格式正確的 git diff 一定對應到正確的行
- `rule`、`additional`、`lexical`、`rrf` 的結果一定是每個測試剛好出現一次，候選在前面，分數由高到低
- 不管 LLM 回答什麼編號，結果不是被拒絕，就是每個測試剛好出現一次
- APFD 一定在 0 到 1 之間，把失敗的測試往前移，分數不會變低
- `rule` 跟 LLM 都排第 1 的測試，合併之後還是第 1
- 每個改壞的版本都還是合法的程式，而且剛好只改一行

## 7. Fault Injection 與 CI

- 模擬的錯誤：壞掉的 JSON、空的回答、亂編的編號或名稱、逾時、連線失敗、HTTP 400 / 413 / 429 / 503、缺少 API key、不支援的 provider、Claude Code 沒有安裝或額度用完。每一種都確認會退回 rule 的順序
- GitHub Actions 每次上傳都在 Ubuntu 上做兩件事：
  1. 跑全部測試，line coverage 低於 85% 就不通過
  2. 下載 TOMLKit，用存下來的順序重跑 3 個實驗案例 (15 種順序)，跟報告的結果不一樣就不通過 (`benchmarks/replay_check.py`)

## 8. Coverage 與 Mutation Testing

目前 175 個測試全部通過，line coverage 98%。coverage 高只代表那一行有跑到，不代表改壞了會被發現，所以用 `rtp_tool.mutation` 故意改壞工具自己，看測試會不會失敗。

第一輪，6 個核心模組 (commit `d767520`，結果在 `self_mutation_score_before.json` 跟 `self_mutation_score.json`)：

| 模組 | 改壞幾次 | 補測試前發現 | 補測試後發現 |
| :--- | :---: | :---: | :---: |
| `rule_prioritizer.py` | 25 | 15 (60%) | 21 (84%) |
| `lexical_prioritizer.py` | 11 | 5 (45%) | 8 (73%) |
| `hybrid_prioritizer.py` | 20 | 8 (40%) | 18 (90%) |
| `metrics.py` | 20 | 12 (60%) | 20 (100%) |
| `diff_parser.py` | 34 | 23 (68%) | 31 (91%) |
| `mutation.py` | 71 | 70 (99%) | 71 (100%) |
| **全部** | **181** | **133 (73%)** | **169 (93%)** |

- 最明顯的漏洞：`metrics.py` 把「前 5 名」的 `r <= 5` 改成 `r > 5`，對應的測試還是全過，因為測試資料的失敗剛好在第 2 跟第 6 名，條件反過來算出來一樣
- 補了 11 個測試 (`tests/test_mutation_survivors.py`)。剩下的 12 個只改到「時間四捨五入到第幾位」這類外面看不出差別的地方

第二輪，最後審查時：

- 把每個界線移動一格 (例如 `<=` 改成 `<`)：23 個裡原本只抓到 11 個，因為舊的測試用 151 個候選去測上限，離界線太遠。補測試後抓到 22 個 (`self_mutation_score.py --boundary`)
- 呼叫 LLM 的模組不在上面 6 個裡，單獨量原本只抓到 97 / 174 (56%)，補測試後 142 / 174 (82%) (`self_mutation_score.py --final`)

## 9. 最後審查修好的 28 個 bug

換另一個 AI 模型從頭審查整個專案後找到的。每一個都先寫出會失敗的測試，再修好。

| 類別 | 問題 | 測試函式 |
| :--- | :--- | :--- |
| 讀取 git diff | `.ci/` 這種資料夾，開頭的點被拿掉 | `test_dot_folder_keeps_its_leading_dot` |
| | 檔名有中文時，改動被算到前一個檔案 | `test_non_ascii_file_name_is_matched_to_the_right_file`、`test_unreadable_header_does_not_credit_the_previous_file` |
| | 目標是 git repo 的子資料夾時，路徑對不上 | `test_paths_are_relative_when_the_target_is_a_sub_folder` |
| | 使用者自己的 git 設定會讓解析失敗 | `test_user_git_configuration_does_not_change_the_result` |
| | 已經 `git add` 的改動看不到 | `test_cli_sees_changes_that_are_already_staged` |
| | 只改檔名的模組被當成沒有改 | `test_module_renamed_without_edits_selects_the_tests_that_ran_it` |
| | 改到沒有測試跑過的行 (預設參數、註解) 就找不到候選 | `test_cli_finds_tests_for_a_changed_default_argument` |
| 記錄 coverage | fixture 裡執行的程式沒有算給用到它的測試 | `test_code_run_by_a_fixture_is_credited_to_the_test` |
| | 在 Python 3.14 上，同一行只記給第一個跑到的測試 | `test_every_test_is_mapped_whatever_coverage_core_is_the_default` |
| | 目標專案開了 `relative_files` 時紀錄是空的 | `test_relative_files_setting_of_the_target_is_understood` |
| | 記錄失敗或是空的，也當成成功 | `test_empty_or_broken_coverage_build_is_an_error` |
| | 紀錄已經過期，沒有提醒 | `test_outdated_coverage_map_gives_a_warning` |
| 執行測試 | 程式壞到連 import 都失敗時，回報「0 個失敗」 | `test_import_error_is_reported_and_not_shown_as_zero_failures` |
| | pytest 參數打錯時，當成沒有測試 | `test_wrong_pytest_argument_is_reported` |
| | 目標專案設定了 `-v` 或 `-qq` 時，收集不到測試 | `test_collection_works_with_verbosity_options_of_the_target` |
| | 測試名稱有中文時對不起來 | `test_non_ascii_test_names_survive_collection_and_ordering` |
| | 收尾 (teardown) 的失敗沒有算進去 | `test_failures_in_teardown_and_in_later_subtests_are_counted` |
| | 第二個以後的 subtest 失敗沒有算進去 | 同上 |
| | 設定「遇到第一個失敗就停」，還是多跑一個 | `test_stop_on_first_fail_runs_nothing_after_it_and_leaves_unknown_metrics_empty` |
| 呼叫 LLM | API key 會出現在錯誤訊息跟紀錄檔 | `test_gemini_key_never_reaches_the_url_the_error_text_or_the_log`、`test_key_in_a_custom_base_url_is_masked_in_the_error_text` |
| | 空的回答沒有正常退回 | `test_empty_openai_reply_falls_back_to_rule` |
| | 附上測試程式碼的功能因為路徑不對，從來沒有生效 | `test_test_source_is_attached_when_nodeid_has_a_path_prefix` |
| | 伺服器說明的錯誤原因沒有記下來 | `test_server_explanation_is_kept_without_the_key` |
| | 很長的 CHANGELOG 會把程式的改動擠出題目 | `test_long_changelog_does_not_push_the_code_out_of_the_prompt` |
| 指令列 | coverage 檔名打錯時沒有提醒 | `test_missing_coverage_file_is_reported_instead_of_ignored` |
| | `--pytest-args` 裡有引號或反斜線時會拆錯 | `test_pytest_args_keep_quoted_values_and_windows_paths` |
| | `--pytest-args` 的值用 `-` 開頭時被拒絕 | `test_outdated_coverage_map_gives_a_warning` |
| | 中文 Windows 上印出特殊字元會當掉 | `test_result_is_printed_even_if_the_console_lacks_a_character` |

修好之後，用實驗腳本把 52 個案例的候選跟排序全部重算，再抽 8 個案例實際重跑 32 種順序，都跟原本存的結果一樣。例外有兩個：

- 改到預設參數時找不到候選：工具修好之後，#07 跟 mut_20 的名次會變前面，但實驗腳本沒有加上這個處理，所以實驗的數字維持原樣
- 附上測試程式碼的功能，實驗時沒有生效，所以結論只適用於 LLM 看不到測試程式碼的情況
