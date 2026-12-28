# 瀏覽器回歸測試

用 Playwright 操作真的練習簿頁面（按鈕、輸入框、匯入匯出），再對照畫面和 localStorage 的內容。預期值都寫死在測試裡，不呼叫引擎的函式來算答案。只給開發和審查用：作答的人不需要安裝任何東西，練習簿照樣是單一 HTML、離線可用（測試時所有對外連線都擋掉）。

## 執行

```bash
pip install -r tests/requirements.txt
python3 -m playwright install chromium        # 或設 CHROME_PATH 用系統的 Chrome
python3 -m pytest tests/test_build.py -q      # 題庫檢查，不需要瀏覽器
python3 -m pytest tests/browser -q            # 瀏覽器回歸測試
```

向 `dev`、`main` 開 PR 和推送到這兩個分支時，`.github/workflows/check.yml` 會在 GitHub Actions 上跑同樣的測試，加上範例題庫的建置、還原和打包檢查。

- `CHROME_PATH=/usr/bin/google-chrome`：改用系統的 Chrome／Chromium。
- `MOCK_EXAM_TEMPLATE=路徑/template.html`：用別的範本產生練習簿，例如修正前的版本，確認測試在舊版會失敗。沒設時用 `assets/template.html`。
- 每個測試用新的瀏覽器 context（獨立的 localStorage）。頁面上有未處理的 JavaScript 錯誤時，該測試失敗。

## 內容

| 檔案 | 測什麼 |
|---|---|
| `browser/test_a1_session_guard.py` | 開始新的一回前先問，不直接蓋掉還沒交卷的模擬考（含只有一題的）；取消、重新整理後題序、選項順序、選擇、位置和已用時間不變；交卷後重練、每日一題換一題、「再來一題」照舊 |
| `browser/test_a2_reset_tombstone.py` | 清除所有進度之後，清除前（含同一毫秒）的紀錄、設定、整卷成績、那一回練習和快照，不從匯入、帳號同步、「這次不列入紀錄」或改回列入回來；補充題和 AI 解析照留 |
| `browser/test_a3_bank_update.py` | 題庫更新後續答：選項換順序照內容對回去（單選、複選、排序、配對、分類），改過的題目清掉暫答、提醒重答；舊版備份明確說明限制 |
| `browser/test_a4_save_failure.py` | 寫不進 localStorage（空間不夠、瀏覽器不允許、匯入後、AI 解析）時畫面說清楚，可以重試、匯出；本機和帳號同步狀態分開 |
| `browser/test_b_batch.py` | 時間到的未作答題數（0/3、1/3、3/3）、時間到交卷後的逐題檢討、計算超時；沒送出的輸入（填空、縮寫、先回想）留在自己那一題、不帶到新的一回；交卷確認不延續到另一回、快速連點只記一次；模擬考打字時的已作答題數、進度條、無障礙標籤、焦點、游標和中文組字；按數字選答案後的 ← → |
| `browser/test_c_batch.py` | 及格邊界不四捨五入（35/44、36/44、32/40 開 `passCount`）、一般模擬考、整套模擬考和主頁一致；檢討後排除、改回、全部排除和填空改判時交卷成績不變、另列調整後分數；沒作答分開寫、不記成答錯、主頁錯題複習的說明 |
| `test_build.py` | `build.py` 的題庫檢查：答案位置寫成 `true`、`false`；易混淆組的 `qs` 放陣列、物件、布林、空值、小數、文字、重複或不存在的題號；`passLine`、`pace` 超出範圍、小數或文字（含邊界值和沒寫時的預設）。錯誤要指出題號和欄位、不能印出 Python 的錯誤訊息、預設建置不產生 HTML；所有測試題庫和範例題庫照樣通過。匯出的題庫檔：`--bank` 直接產生（圖片跟著檔案走，`--images-json` 優先）、`--extract` 拆成 `bank.json`、`images.json`、`extras.json`；作答紀錄備份、版本太新、壞掉的檔案和一般題庫 JSON 給看得懂的說明；`config.bankExport` 只能是 `true`、`false` |
| `browser/test_d_parity.py` | 同一份題庫給 `build.py` 和頁面的 `loadBank` 讀：`build.py` 通過時頁面要採用每一題、每一個易混淆組，答案和設定值不變；頁面丟掉或改用預設值的（`passLine`、`pace`、`bankExport`），`build.py` 要在同一題、同一組、同一個欄位報錯，頁面也要提醒 |
| `browser/test_e_bank_export.py` | 主頁「匯出題庫」：匯出的 `bank`、`images` 和資料區塊一字不差，`build.py --bank`、`--extract` 拿它重新產生或拆回的結果和原本一樣；作答者新增的補充題和自訂題組要勾選才帶、刪掉的不帶、不混進題庫、不改作答紀錄；`config.bankExport` 是 `false` 時沒有按鈕、寫錯時照常顯示並提醒；不能寫入剪貼簿時的文字框、Claude 的 `downloads` 能力和沒有下載能力時只能複製 |
| `browser/test_f_manual_void.py` | 作答的人自己把題目標成「有爭議，不可作答」：理由可寫可不寫、可以改，Esc 和取消不改任何東西，理由欄裡打字不觸發作答快速鍵；題庫地圖、圖例和出題範圍的題數，取消標記後作答紀錄回來；練習成績頁不計分、模擬考交卷成績不變只調整另一行、還沒交卷沒有按鈕；考我一題、快速瀏覽、上一題回看和重新整理；清除所有進度保留、備份匯出匯入依時間合併、帳號同步（含較舊引擎寫的沒有 `voids` 的帳號資料）；題庫標的不可作答和自己新增的補充題沒有按鈕；題庫更新後（`kinds-v1` → `kinds-v2`）只有標記之後內容改過的題目提醒，和答案無關的順序不算，標記不自動取消，「仍然保留標記」、改理由和一次全部保留之後不再提醒 |
| `browser/test_regression.py` | 既有功能：604 題整套模擬考續答和交卷、範例題庫七種題型的直接看答案、模擬考交卷後逐題檢討 |

## 測試資料

`fixtures/banks` 是合成題庫，沒有真實考題。`basic-v1`、`basic-v2`、`full-3`、`input-3`、`scale-604`、`threshold-44` 和 `fixtures/backups/basic-v1-progress.json`（2026-11-15 引擎匯出、沒有新欄位的舊備份）來自 2026-12-14 的審查資料包；`kinds-v1`、`kinds-v2` 是同一個 `config.id` 的兩版，用來測跨版本續答：選項換順序、只改解析、只改正解、選項文字改了、題型改了、複選、排序、配對、分類換順序、填空不變、題目撤回。`threshold-40` 是 `threshold-44` 的前 40 題、開 `passCount`、沒有卷別，用來測剛好 80% 的及格邊界。`fixtures/negative` 是審查資料包裡格式錯誤的三個題庫（`bool-index`、`nested-group`、`bad-config`）。
