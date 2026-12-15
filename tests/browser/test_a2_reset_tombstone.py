"""A2：按過「清除所有進度」之後，清除前（含同一毫秒）的資料不能透過匯入、同步、排除或再列入重建。

重現（修正前）：basic-v1 先從地圖把 Q1 答對一次，再開全部 3 題練習、在 Q1 答錯，留在該題退出並備份。
清除所有進度後匯入舊備份，預覽說舊紀錄不匯入、但會接回未完成的練習；接回後在 Q1 按「這次不列入紀錄」，
清除前那 1 次答對又回來了。full-3 的整卷成績也會跟著舊設定回來。
"""
import json

from playwright.sync_api import expect

from helpers import (click_act, exam_mode, export_backup, home, load_backup_text, open_wb, pick_text,
                     qnum, reset_all, stored)

CID = "qa-mock-basic"


def confirm_or_close(page):
    if page.locator('[data-act="bk-confirm"]').count():
        click_act(page, "bk-confirm")
    else:
        click_act(page, "bk-cancel")


def test_old_snapshot_cannot_resurrect_cleared_record(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    page.locator('[data-recall="0"]').click()
    page.locator('#app [data-q="1"]').first.click()
    pick_text(page, "yes")
    click_act(page, "next")
    assert stored(page, CID)["stats"]["1"]["c"] == 1

    click_act(page, "start")
    for _ in range(3):
        if qnum(page) == 1:
            pick_text(page, "no")
            break
        click_act(page, "skip-next")
    assert stored(page, CID)["stats"]["1"]["w"] == 1
    home(page)
    backup = export_backup(page)

    reset_all(page)
    st = stored(page, CID)
    assert st["stats"] == {} and st["session"] is None and st["resetAt"] > 0

    preview = load_backup_text(page, backup)
    assert "接著做" not in preview, "清除前開始的練習不能接回：" + preview
    assert "不接回" in preview
    confirm_or_close(page)

    # 修正前這裡會接回舊練習；照原本的重現步驟按「這次不列入紀錄」，看舊紀錄有沒有復活
    if stored(page, CID)["session"]:
        click_act(page, "resume")
        click_act(page, "exclude")
    rec = stored(page, CID)["stats"].get("1")
    assert not rec or (rec.get("c", 0) == 0 and rec.get("w", 0) == 0), f"清除前的紀錄復活了：{rec}"
    assert stored(page, CID)["session"] is None
    assert "s-new" in page.locator('#app [data-q="1"]').first.get_attribute("class")


def test_old_full_result_does_not_return(ctx, workbook):
    cid = "qa-mock-full-3"
    page = open_wb(ctx, workbook("full-3"))
    page.locator('[data-full="A"]').click()
    for text in ("yes", "yes", "no"):
        pick_text(page, text)
        if page.locator('[data-act="exam-next"]').is_enabled():
            click_act(page, "exam-next")
    click_act(page, "exam-submit")
    click_act(page, "exam-submit")
    click_act(page, "home")
    expect(page.locator('[data-full="A"]')).to_contain_text("上次 2 / 3")
    backup = export_backup(page)

    reset_all(page)
    expect(page.locator('[data-full="A"]')).to_contain_text("還沒考過")
    preview = load_backup_text(page, backup)
    assert "改用備份裡的" not in preview, preview
    confirm_or_close(page)
    expect(page.locator('[data-full="A"]')).to_contain_text("還沒考過")
    assert not (stored(page, cid)["prefs"].get("fullRes") or {}).get("A")


def wrapped(state):
    return json.dumps({"format": "mock-exam-progress", "formatVersion": 1, "engine": "test", "id": CID,
                       "title": "QA 練習簿 basic-v1", "exportedAt": "2026-12-14T00:00:00.000Z", "state": state})


def rec(c, w, last, t):
    return {"c": c, "w": w, "s": 1 if last == "c" else 0, "last": last, "h": last, "p": [0 if last == "c" else 1],
            "t": t, "lv": 1 if last == "c" else 0, "due": t + 864e5}


def session(t0, **extra):
    s = {"mode": "all", "ids": [1, 2, 3], "i": 0, "orders": {"1": [0, 1], "2": [0, 1], "3": [0, 1]}, "arr": {},
         "answers": {}, "done": False}
    if t0 is not None:
        s["t0"] = t0
    s.update(extra)
    return s


def after_reset(page):
    reset_all(page)
    return stored(page, CID)["resetAt"]


def extra(k, t):
    return {"k": k, "q": f"X{k}", "o": ["p", "q"], "a": 0, "e": "", "flag": False, "t": t}


def test_same_millisecond_is_before_reset(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    # 清除前就有的補充題和 AI 解析：清除和匯入之後都要還在
    st0 = stored(page, CID) or {"v": 1, "stats": {}, "marks": {}, "groups": {}, "resetAt": 0, "prefs": {"recall": True, "t": 0},
                                "session": None, "updatedAt": 1}
    st0["extras"] = {"1": extra(1, 1000)}
    page.evaluate("([k, v, a]) => { localStorage.setItem(k, JSON.stringify(v)); localStorage.setItem(a, JSON.stringify({'1': {text: 'note', t: 1}})); }",
                  ["qa-mock-basic-progress-v1", st0, "qa-mock-basic-ai-v1"])
    page.reload()
    page.wait_for_selector("h1")
    R = after_reset(page)
    backup = wrapped({"v": 1, "resetAt": 0, "updatedAt": R + 1, "extras": {"2": extra(2, R + 1), "3": extra(3, R - 1)}, "groups": {},
                      "stats": {"1": rec(1, 0, "c", R), "2": rec(1, 0, "c", R + 1)},
                      "marks": {"3": {"on": True, "t": R}},
                      "prefs": {"recall": True, "t": R, "timerMode": "up"},
                      "session": session(R, exam=True, picks={"1": 0})})
    preview = load_backup_text(page, backup)
    assert "接著做" not in preview
    confirm_or_close(page)
    st = stored(page, CID)
    assert sorted(st["stats"]) == ["2"], st["stats"]
    assert not any(m.get("on") for m in st["marks"].values())
    assert st["prefs"].get("timerMode") in (None, "off"), "清除同一毫秒的設定不能匯入"
    assert st["session"] is None
    assert sorted(st["extras"]) == ["1", "2", "3"], "補充題照原本的規則保留和合併"
    assert page.evaluate("JSON.parse(localStorage.getItem('qa-mock-basic-ai-v1'))['1']['text']") == "note"


def test_snapshot_from_before_reset_is_not_restored(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    page.locator('[data-recall="0"]').click()
    R = after_reset(page)
    # 這一回在清除之後才開始（t0 > R），但存下的快照是清除前的紀錄（例如另一台裝置還沒收到清除）
    backup = wrapped({"v": 1, "resetAt": R, "updatedAt": R + 3, "extras": {}, "groups": {}, "marks": {},
                      "stats": {"1": rec(0, 1, "w", R + 2)},
                      "prefs": {"recall": False, "t": R + 1},
                      "session": session(R + 1, answers={"1": 1}, snap={"1": rec(5, 0, "c", R)})})
    load_backup_text(page, backup)
    click_act(page, "bk-confirm")
    assert stored(page, CID)["session"]["ids"] == [1, 2, 3]
    click_act(page, "resume")
    assert qnum(page) == 1
    click_act(page, "exclude")
    r1 = stored(page, CID)["stats"]["1"]
    assert r1["c"] == 0 and r1["w"] == 0, f"清除前的快照被當成新紀錄：{r1}"
    click_act(page, "exclude")   # 改回列入紀錄：只記這一回在清除後的那次作答
    r1 = stored(page, CID)["stats"]["1"]
    assert r1["c"] == 0 and r1["w"] == 1, r1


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


def test_sync_does_not_bring_back_pre_reset_data(ctx, workbook):
    R = 1797000000000
    local = {"v": 1, "stats": {}, "marks": {}, "extras": {}, "groups": {}, "resetAt": R,
             "prefs": {"recall": True, "t": 0}, "session": None, "updatedAt": R}
    remote = {"v": 1, "resetAt": 0, "updatedAt": R + 5000, "extras": {}, "groups": {}, "marks": {},
              "stats": {"1": rec(1, 0, "c", R - 5000), "2": rec(1, 0, "c", R + 5000)},
              "prefs": {"recall": True, "t": R + 3000, "timerMode": "up",
                        "fullRes": {"A": {"r": 2, "n": 3, "t": R - 4000}}},
              "session": session(R - 3000, exam=True, picks={"1": 0})}
    page = ctx.new_page()
    page.add_init_script(f"({REMOTE_MOCK})({json.dumps(['qa-mock-basic-progress-v1', local, remote])})")
    page.goto(workbook("basic-v1"))
    page.wait_for_selector("h1")
    expect(page.locator("#sync")).to_contain_text("同步到你的 Claude 帳號")
    page.wait_for_timeout(300)
    st = stored(page, CID)
    assert sorted(st["stats"]) == ["2"]
    assert st["prefs"].get("timerMode") == "up", "清除後才改的設定照常同步"
    assert not (st["prefs"].get("fullRes") or {}).get("A"), "清除前的整卷成績不能跟著設定回來"
    assert st["session"] is None, "清除前開始的那一回不能從帳號接回"
    page.wait_for_function("() => window.__remote.sets.length > 0")
    pushed = page.evaluate("() => window.__remote.doc")
    assert sorted(pushed["stats"]) == ["2"] and pushed["session"] is None and pushed["resetAt"] == R


def test_sync_drops_legacy_session_that_predates_reset(ctx, workbook):
    R = 1797000000000
    local = {"v": 1, "stats": {}, "marks": {}, "extras": {}, "groups": {}, "resetAt": R,
             "prefs": {"recall": True, "t": 0}, "session": None, "updatedAt": R}
    remote = {"v": 1, "resetAt": 0, "updatedAt": R + 5000, "extras": {}, "groups": {}, "marks": {}, "stats": {},
              "prefs": {"recall": True, "t": 0}, "session": session(None, exam=True, picks={"1": 0})}
    page = ctx.new_page()
    page.add_init_script(f"({REMOTE_MOCK})({json.dumps(['qa-mock-basic-progress-v1', local, remote])})")
    page.goto(workbook("basic-v1"))
    page.wait_for_selector("h1")
    expect(page.locator("#sync")).to_contain_text("同步到你的 Claude 帳號")
    page.wait_for_timeout(300)
    assert stored(page, CID)["session"] is None
