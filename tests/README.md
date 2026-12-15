# 瀏覽器回歸測試

用 Playwright 操作真的練習簿頁面（按鈕、輸入框、匯入匯出），再對照畫面和 localStorage 的內容。預期值都寫死在測試裡，不呼叫引擎的函式來算答案。只給開發和審查用：作答的人不需要安裝任何東西，練習簿照樣是單一 HTML、離線可用（測試時所有對外連線都擋掉）。

## 執行

```bash
pip install pytest playwright
python3 -m playwright install chromium        # 或設 CHROME_PATH 用系統的 Chrome
python3 -m pytest tests/browser -q
```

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
| `browser/test_regression.py` | 既有功能：604 題整套模擬考續答和交卷、範例題庫七種題型的直接看答案、模擬考交卷後逐題檢討 |

## 測試資料

`fixtures/banks` 是合成題庫，沒有真實考題。`basic-v1`、`basic-v2`、`full-3`、`input-3`、`scale-604`、`threshold-44` 和 `fixtures/backups/basic-v1-progress.json`（2026-11-15 引擎匯出、沒有新欄位的舊備份）來自 2026-12-14 的審查資料包；`kinds-v1`、`kinds-v2` 是同一個 `config.id` 的兩版，用來測跨版本續答：選項換順序、只改解析、只改正解、選項文字改了、題型改了、複選、排序、配對、分類換順序、填空不變、題目撤回。`threshold-40` 是 `threshold-44` 的前 40 題、開 `passCount`、沒有卷別，用來測剛好 80% 的及格邊界。
