"""F：作答的人自己把題目標成「有爭議，不可作答」（引擎版本 2026-12-28）。

- 題目頁的「這題有爭議，標為不可作答」：理由可寫可不寫，按確認才生效；Esc、取消不改任何東西；在理由欄打字不會觸發作答的快速鍵。
- 標了之後和題庫的 void 一樣：題庫地圖灰色刪除線、圖例寫出自己標的題數、出題範圍的題數扣掉；作答紀錄不動，取消標記就回來。
- 存在 state.voids（{"題號": {on, t, note}}），跟著帳號同步、在備份檔裡，「清除所有進度」不清掉。
- 這一回裡剛標的題目：練習的成績頁不計分；模擬考交卷成績不變、調整後的分數扣掉。還沒交卷的模擬考裡沒有按鈕。
"""
import json

from playwright.sync_api import expect

from helpers import (backup_json, click_act, exam_mode, export_backup, load_backup_text, open_wb, pick_text,
                     put_state, qnum, reset_all, set_count, stored)

CID = "qa-mock-basic"
ASK = '[data-act="void-open"]'


def direct_options(page):
    """「直接看選項」：不用先回想，選項一開始就出現。"""
    page.locator('[data-recall="0"]').click()


def all_count(page):
    """出題範圍「全部題目」按鈕上的題數。"""
    return int(page.locator('[data-scope="all"] .n').inner_text())


def mark_void(page, note=None):
    page.locator(ASK).first.click()
    expect(page.locator("#vf-note")).to_be_focused()
    if note is not None:
        page.locator("#vf-note").fill(note)
    click_act(page, "void-save")
    expect(page.locator("#vh")).to_be_visible()


def test_mark_with_reason_then_undo(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    direct_options(page)
    assert all_count(page) == 3
    page.locator('.cell[data-q="2"]').click()
    expect(page.locator(ASK)).to_have_text("這題有爭議，標為不可作答")
    mark_void(page, "兩個選項都說得通")

    expect(page.locator(".qhead .src-void")).to_have_text("不可作答（自己標的）")
    expect(page.locator(".fb.void")).to_contain_text("兩個選項都說得通")
    expect(page.locator("button.opt")).to_have_count(0)
    v = stored(page, CID)["voids"]["2"]
    assert v["on"] is True and v["note"] == "兩個選項都說得通" and v["t"] > 0, v
    assert "2" not in stored(page, CID)["stats"], "標記不會寫作答紀錄"

    click_act(page, "next")   # 只有一題：回主頁
    expect(page.locator('.cell[data-q="2"]')).to_have_class("cell s-void s-uvoid")
    expect(page.locator(".legend")).to_contain_text("不可作答 1（其中你標的 1）")
    assert all_count(page) == 2

    page.locator('.cell[data-q="2"]').click()
    click_act(page, "void-undo")
    expect(page.locator("button.opt")).to_have_count(2)
    expect(page.locator("#qh")).to_be_focused()
    v = stored(page, CID)["voids"]["2"]
    assert v["on"] is False and v["note"] == "兩個選項都說得通", "取消標記留下 on: false，理由留著"
    pick_text(page, "yes")
    assert stored(page, CID)["stats"]["2"]["c"] == 1
    click_act(page, "next")
    assert all_count(page) == 3
    expect(page.locator('.cell[data-q="2"]')).not_to_have_class("cell s-void s-uvoid")


def test_reason_is_optional_and_editable(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    page.locator('.cell[data-q="1"]').click()
    mark_void(page)
    expect(page.locator(".fb.void")).to_contain_text("沒有寫理由。")
    assert stored(page, CID)["voids"]["1"]["note"] == ""
    click_act(page, "void-open")   # 補上理由
    expect(page.locator("#vf-h")).to_have_text("修改標成不可作答的理由")
    page.locator("#vf-note").fill("  教材第 3 章寫的是另一個數字  ")
    click_act(page, "void-save")
    expect(page.locator(".fb.void")).to_contain_text("教材第 3 章寫的是另一個數字")
    v = stored(page, CID)["voids"]["1"]
    assert v["on"] is True and v["note"] == "教材第 3 章寫的是另一個數字", "前後空白拿掉"


def test_escape_and_cancel_change_nothing(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    direct_options(page)
    page.locator('.cell[data-q="1"]').click()
    page.locator(ASK).click()
    page.locator("#vf-note").fill("先寫一點")
    page.keyboard.press("Escape")
    expect(page.locator("#vf-note")).to_have_count(0)
    expect(page.locator(ASK)).to_be_focused()
    page.locator(ASK).click()
    click_act(page, "void-cancel")
    expect(page.locator("#vf-note")).to_have_count(0)
    st = stored(page, CID)
    assert not (st or {}).get("voids"), st and st.get("voids")
    expect(page.locator("button.opt")).to_have_count(2)


def test_typing_reason_does_not_trigger_answer_keys(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    direct_options(page)
    page.locator('.cell[data-q="1"]').click()
    page.locator(ASK).click()
    page.locator("#vf-note").press_sequentially("1a m")
    page.keyboard.press("Enter")
    page.keyboard.press("ArrowRight")
    expect(page.locator("#vf-note")).to_have_value("1a m\n")
    expect(page.locator("button.opt:disabled")).to_have_count(0)
    st = stored(page, CID)
    assert not (st or {}).get("stats"), "在理由欄打字不能選答案"
    assert not ((st or {}).get("marks") or {}).get("1"), "M 不能標記題目"


def test_mark_after_answering_in_practice_is_not_scored(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    direct_options(page)
    set_count(page, 0)
    click_act(page, "start")
    first = qnum(page)
    pick_text(page, "no")   # 答錯，再標成有爭議
    expect(page.locator(".fb " + ASK)).to_be_visible()
    mark_void(page, "題目寫錯")
    assert stored(page, CID)["stats"][str(first)]["w"] == 1, "作答紀錄不動"
    click_act(page, "next")
    pick_text(page, "yes")
    click_act(page, "next")
    pick_text(page, "yes")
    click_act(page, "next")
    expect(page.locator("h1")).to_have_text("這回答對 2 / 2 題")
    expect(page.locator(".top .sub").last).to_contain_text("另有 1 題標成不可作答，不計分。")
    expect(page.locator('[data-act="retry-wrong"]')).to_have_count(0)
    click_act(page, "home")
    expect(page.locator('[data-scope="review"]')).to_have_count(1)
    assert int(page.locator('[data-scope="review"] .n').inner_text()) == 0, "答錯的那題標成不可作答，不進錯題複習"


def test_go_back_to_marked_question_in_practice(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    direct_options(page)
    set_count(page, 0)
    click_act(page, "start")
    mark_void(page)   # 作答前就標
    click_act(page, "next")
    click_act(page, "go-prev")
    expect(page.locator(".qhead .src-void")).to_have_text("不可作答（自己標的）")
    page.reload()
    page.wait_for_selector("h1")
    assert len(stored(page, CID)["session"]["ids"]) == 3, "自己標的題目留在這一回裡，不會被拿掉"


def test_exam_has_no_button_until_submitted(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    exam_mode(page)
    set_count(page, 0)
    click_act(page, "start")
    expect(page.locator(ASK)).to_have_count(0)
    for i in range(3):
        pick_text(page, "no" if i == 0 else "yes")
        if i < 2:
            click_act(page, "exam-next")
    click_act(page, "exam-submit")
    click_act(page, "exam-submit")
    expect(page.locator("h1")).to_have_text("模擬考成績：答對 2 / 3 題")
    click_act(page, "exam-review", i="0")
    mark_void(page, "選項有問題")
    click_act(page, "next")
    click_act(page, "review-prev")
    expect(page.locator(".qhead .src-void")).to_be_visible()
    for _ in range(5):
        if page.locator(".score").count():
            break
        click_act(page, "next")
    expect(page.locator("h1")).to_have_text("模擬考成績：答對 2 / 3 題")
    expect(page.locator(".adj")).to_contain_text("扣掉標成不可作答的 1 題：答對 2 / 2 題")
    expect(page.locator(".wl")).to_contain_text("不可作答")
    expect(page.locator('[data-act="retry-wrong"]')).to_have_count(0)


def test_lucky_keeps_going_after_marking(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    direct_options(page)
    click_act(page, "lucky")
    first = qnum(page)
    mark_void(page)
    expect(page.locator('[data-act="next"]')).to_have_text("再來一題")
    click_act(page, "next")
    expect(page.locator("button.opt")).to_have_count(2)
    assert qnum(page) != first


def test_browse_can_mark_and_undo(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    click_act(page, "browse-open")
    n = qnum(page)
    page.locator(ASK).click()
    page.locator("#vf-note").fill("瀏覽時發現")
    page.keyboard.press("e")   # 理由欄裡的 E 不切換解析
    click_act(page, "void-save")
    expect(page.locator(".bvoid")).to_contain_text("瀏覽時發現e")
    assert stored(page, CID)["voids"][str(n)]["on"] is True
    click_act(page, "void-undo")
    expect(page.locator(".bvoid")).to_have_count(0)
    assert stored(page, CID)["voids"][str(n)]["on"] is False


def test_reset_keeps_marks_and_backup_round_trip(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    page.locator('.cell[data-q="3"]').click()
    mark_void(page, "重複題")
    click_act(page, "next")
    reset_all(page)
    assert stored(page, CID)["voids"]["3"]["on"] is True, "清除所有進度不清掉自己標的不可作答"
    expect(page.locator('.cell[data-q="3"]')).to_have_class("cell s-void s-uvoid")

    text = export_backup(page)
    assert json.loads(text)["state"]["voids"]["3"]["note"] == "重複題"

    other = open_wb(ctx, workbook("basic-v1"), ctx.new_page())
    other.evaluate("k => localStorage.removeItem(k)", f"{CID}-progress-v1")
    other.reload()
    other.wait_for_selector("h1")
    preview = load_backup_text(other, text)
    assert "有爭議、不可作答的標記 1 筆" in preview, preview


def test_import_merges_by_time(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    T = 1797000000000
    put_state(page, CID, {"v": 1, "stats": {}, "marks": {}, "extras": {}, "groups": {}, "resetAt": 0,
                          "voids": {"1": {"on": True, "t": T + 10, "note": "這裡較新"}},
                          "prefs": {"recall": True, "t": 0}, "session": None, "updatedAt": T})
    page.reload()
    page.wait_for_selector("h1")
    backup = {"format": "mock-exam-progress", "formatVersion": 1, "id": CID, "title": "x", "exportedAt": "2026-12-28T00:00:00Z",
              "state": {"v": 1, "stats": {}, "marks": {}, "extras": {}, "groups": {}, "resetAt": 0, "updatedAt": T,
                        "voids": {"1": {"on": False, "t": T, "note": "備份較舊"}, "2": {"on": True, "t": T, "note": "備份新增"}},
                        "prefs": {"recall": True, "t": 0}, "session": None}}
    preview = load_backup_text(page, backup_json(backup))
    assert "有爭議、不可作答的標記 1 筆" in preview, preview
    click_act(page, "bk-confirm")
    v = stored(page, CID)["voids"]
    assert v["1"]["note"] == "這裡較新" and v["1"]["on"] is True and v["2"]["note"] == "備份新增", v
    expect(page.locator('.cell[data-q="1"]')).to_have_class("cell s-void s-uvoid")
    expect(page.locator('.cell[data-q="2"]')).to_have_class("cell s-void s-uvoid")


REMOTE_MOCK = """
([key, local, remote]) => {
  window.__remote = {doc: remote, sets: []};
  window.claude = {use: async cap => {
    if (cap === "db") return {doc: path => ({
      get: async () => path.endsWith("-progress") && window.__remote.doc
        ? {exists: true, data: () => JSON.parse(JSON.stringify(window.__remote.doc))} : {exists: false, data: () => null},
      set: async v => { if (path.endsWith("-progress")){ window.__remote.doc = JSON.parse(JSON.stringify(v)); window.__remote.sets.push(v); } }
    })};
    if (cap === "user") return {id: async () => "u1"};
    return null;
  }};
  if (!sessionStorage.getItem("seeded")){ localStorage.setItem(key, JSON.stringify(local)); sessionStorage.setItem("seeded", "1"); }
}
"""


def test_account_sync_merges_and_old_engine_doc_does_not_erase(ctx, workbook):
    T = 1797000000000
    local = {"v": 1, "stats": {}, "marks": {}, "extras": {}, "groups": {}, "resetAt": 0,
             "voids": {"1": {"on": True, "t": T, "note": "本機標的"}},
             "prefs": {"recall": True, "t": 0}, "session": None, "updatedAt": T}
    # 帳號上的資料是較舊的引擎寫的（沒有 voids），另一題是另一台裝置用新版標的那種情況放在第二步
    remote = {"v": 1, "resetAt": 0, "updatedAt": T + 5000, "extras": {}, "groups": {}, "marks": {}, "stats": {},
              "prefs": {"recall": True, "t": 0}, "session": None}
    page = ctx.new_page()
    page.add_init_script(f"({REMOTE_MOCK})({json.dumps([CID + '-progress-v1', local, remote])})")
    page.goto(workbook("basic-v1"))
    page.wait_for_selector("h1")
    expect(page.locator("#sync")).to_contain_text("同步到你的 Claude 帳號")
    page.wait_for_function("() => window.__remote.sets.length > 0")
    pushed = page.evaluate("() => window.__remote.doc")
    assert pushed["voids"]["1"]["note"] == "本機標的", "帳號上沒有 voids 時，本機的照留並補傳"

    # 另一台裝置用新版標了第 2 題、取消了第 1 題（時間較新）：逐筆依 t 合併
    remote2 = dict(pushed, updatedAt=T + 9000,
                   voids={"1": {"on": False, "t": T + 9000, "note": "本機標的"}, "2": {"on": True, "t": T + 9000, "note": "另一台標的"}})
    page2 = ctx.new_page()
    page2.add_init_script(f"({REMOTE_MOCK})({json.dumps([CID + '-progress-v1', local, remote2])})")
    page2.goto(workbook("basic-v1"))
    page2.wait_for_selector("h1")
    expect(page2.locator('.cell[data-q="2"]')).to_have_class("cell s-void s-uvoid")
    expect(page2.locator('.cell[data-q="1"]')).to_have_class("cell s-new")
    v = stored(page2, CID)["voids"]
    assert v["1"]["on"] is False and v["2"]["note"] == "另一台標的", v


def test_bank_void_and_user_extras_have_no_button(ctx, workbook):
    page = open_wb(ctx, workbook("kinds-v2"))
    T = 1797000000000
    put_state(page, "qa-mock-kinds", {"v": 1, "stats": {}, "marks": {}, "groups": {}, "resetAt": 0, "voids": {},
                                      "extras": {"1": {"k": 1, "q": "自己新增的題目", "o": ["a", "b"], "a": 0, "e": "", "t": T}},
                                      "prefs": {"recall": False, "t": T}, "session": None, "updatedAt": T})
    page.reload()
    page.wait_for_selector("h1")
    # 題庫標的不可作答（第 11 題）：畫面和以前一樣，沒有自己標的按鈕和取消標記
    page.locator('.cell[data-q="11"]').click()
    expect(page.locator(".qhead .src-void")).to_have_text("不可作答")
    expect(page.locator(".fb.void")).to_contain_text("withdrawn for the test")
    expect(page.locator(ASK)).to_have_count(0)
    expect(page.locator('[data-act="void-undo"]')).to_have_count(0)
    click_act(page, "next")
    # 頁面上新增的補充題：可以直接編輯或刪除，不用標
    page.locator('.cell[data-q="10001"]').click()
    expect(page.locator("button.opt")).to_have_count(2)
    expect(page.locator(ASK)).to_have_count(0)
    pick_text(page, "a")
    expect(page.locator('[data-act="edit-extra"]')).to_be_visible()
    expect(page.locator(ASK)).to_have_count(0)
    click_act(page, "next")
    # 一般題目照常有按鈕
    page.locator('.cell[data-q="1"]').click()
    expect(page.locator(ASK)).to_have_count(1)


# ---------- 題庫更新後的提醒（標記照留、提醒作答的人） ----------

def test_bank_update_reminds_but_keeps_marks(ctx, workbook):
    """kinds-v1 → kinds-v2（同一個 config.id）：標記之後題目改過的才提醒；和答案無關的順序不算；題庫也標了 void 的以題庫為準。"""
    page = open_wb(ctx, workbook("kinds-v1"))
    for n in range(1, 12):
        page.locator(f'.cell[data-q="{n}"]').click()
        mark_void(page, f"理由 {n}")
        click_act(page, "next")
    expect(page.locator("#vstale")).to_have_count(0)
    before = stored(page, "qa-mock-kinds")["voids"]
    assert all(isinstance(before[str(n)]["h"], str) for n in range(1, 12))

    open_wb(ctx, workbook("kinds-v2"), page)
    stale = [2, 3, 4, 5, 7]   # 解析、正解、選項文字、題型、排序題的順序（就是答案）改了
    expect(page.locator("#vstale")).to_contain_text("有 5 題在標記之後改過")
    expect(page.locator("#vstale .vstale-list [data-q]")).to_have_text([f"第 {n} 題" for n in stale])
    for n in range(1, 11):
        cls = "cell s-void s-uvoid s-ustale" if n in stale else "cell s-void s-uvoid"
        expect(page.locator(f'.cell[data-q="{n}"]')).to_have_class(cls)
    expect(page.locator('.cell[data-q="11"]')).to_have_class("cell s-void")   # 題庫標的不可作答，以題庫為準
    v = stored(page, "qa-mock-kinds")["voids"]
    assert all(v[str(n)]["on"] is True for n in range(1, 12)), "題庫更新不會自動取消標記"

    # 看過第 3 題，還是有問題：仍然保留標記
    page.locator('#vstale [data-q="3"]').click()
    expect(page.locator(".vstale-note")).to_contain_text("這題在你標記之後改過")
    expect(page.locator(".fb.void")).to_contain_text("理由 3")
    click_act(page, "void-keep")
    expect(page.locator(".vstale-note")).to_have_count(0)
    expect(page.locator('[data-act="void-keep"]')).to_have_count(0)
    v3 = stored(page, "qa-mock-kinds")["voids"]["3"]
    assert v3["on"] is True and v3["note"] == "理由 3" and v3["h"] != before["3"]["h"]
    click_act(page, "next")
    expect(page.locator("#vstale")).to_contain_text("有 4 題在標記之後改過")

    # 第 4 題修好了：取消標記，恢復作答
    page.locator('#vstale [data-q="4"]').click()
    click_act(page, "void-undo")
    expect(page.locator(".fb.void")).to_have_count(0)   # 回到一般作答畫面（預設先回想，選項還藏著）
    expect(page.locator(".qhead .src-void")).to_have_count(0)
    click_act(page, "quit")
    expect(page.locator("#vstale")).to_contain_text("有 3 題在標記之後改過")

    # 其他的一次保留
    click_act(page, "void-keep-all")
    expect(page.locator("#vstale")).to_have_count(0)
    expect(page.locator(".cell.s-ustale")).to_have_count(0)
    page.reload()
    page.wait_for_selector("h1")
    expect(page.locator("#vstale")).to_have_count(0)


def test_editing_reason_counts_as_seen(ctx, workbook):
    page = open_wb(ctx, workbook("kinds-v1"))
    page.locator('.cell[data-q="3"]').click()
    mark_void(page)
    click_act(page, "next")
    open_wb(ctx, workbook("kinds-v2"), page)
    expect(page.locator('.cell[data-q="3"]')).to_have_class("cell s-void s-uvoid s-ustale")
    page.locator('.cell[data-q="3"]').click()
    click_act(page, "void-open")
    page.locator("#vf-note").fill("改了正解，但還是不對")
    click_act(page, "void-save")
    expect(page.locator(".vstale-note")).to_have_count(0)
    click_act(page, "next")
    expect(page.locator("#vstale")).to_have_count(0)
