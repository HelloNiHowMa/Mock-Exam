"""B 批：答題、倒數與檢討流程。

B1 時間到時漏算已答題，交卷後檢討又被時間到的畫面擋住。
B2 沒送出的輸入跑到下一題，重練又看到上次的輸入。
B3 交卷確認（再按一次交卷）延續到另一回。
B4 模擬考輸入後已答題數、進度條、無障礙標籤沒更新；按數字選答案後 ← → 換不了題。
"""
import pytest
from playwright.sync_api import expect

from helpers import (click_act, exam_mode, heading, home, open_wb, pick_text, qnum, set_count, stored)

CID = "qa-mock-basic"
HOUR = 3600 * 1000


def total_attempts(st):
    return sum(r.get("c", 0) + r.get("w", 0) for r in st["stats"].values())


# ---------- B1 ----------

def start_countdown_exam(page, answered):
    exam_mode(page)
    page.locator('[data-timer="down"]').click()
    click_act(page, "start")
    for _ in range(answered):
        pick_text(page, "yes")
        if page.locator('[data-act="exam-next"]').is_enabled():
            click_act(page, "exam-next")


@pytest.mark.parametrize("answered,left", [(0, 3), (1, 2), (3, 0)])
def test_timeup_counts_exam_picks_and_review_is_not_blocked(ctx, workbook, answered, left):
    page = ctx.new_page()
    page.clock.install()
    open_wb(ctx, workbook("basic-v1"), page)
    start_countdown_exam(page, answered)
    page.clock.fast_forward(HOUR)
    page.clock.run_for(1000)
    expect(page.locator(".halt.timeup")).to_contain_text(f"還有 {left} 題沒作答")

    click_act(page, "finish")
    expect(page.locator("h1")).to_contain_text("模擬考成績")
    if left:
        expect(page.locator(".score")).to_contain_text(f"沒作答 {left} 題")   # C3 起分開寫答錯和沒作答
    attempts = total_attempts(stored(page, CID))
    assert attempts == answered, "交卷時只記一次"

    # 逐題檢討：不再出現時間到、可以前後題、鍵盤可用、不增加作答次數
    click_act(page, "exam-review")
    expect(page.locator(".halt.timeup")).to_have_count(0)
    expect(page.locator("#fbh")).to_be_visible()
    expect(page.locator('[data-act="pause"]')).to_have_count(0)   # 交卷後沒有暫停可按
    first = heading(page)
    page.locator("#qh").focus()
    page.keyboard.press("ArrowRight")
    assert heading(page) != first, "檢討時 → 要能換題"
    click_act(page, "review-prev")
    assert heading(page) == first
    for _ in range(3):
        expect(page.locator(".halt.timeup")).to_have_count(0)
        click_act(page, "next")
    expect(page.locator("h1")).to_contain_text("模擬考成績")
    assert total_attempts(stored(page, CID)) == attempts
    assert stored(page, CID)["session"]["submitted"] is True


def test_timeup_overtime_still_available(ctx, workbook):
    page = ctx.new_page()
    page.clock.install()
    open_wb(ctx, workbook("basic-v1"), page)
    start_countdown_exam(page, 1)
    page.clock.fast_forward(HOUR)
    page.clock.run_for(1000)
    click_act(page, "overtime")
    expect(page.locator(".halt.timeup")).to_have_count(0)
    expect(page.locator("#timer")).to_contain_text("超時")
    pick_text(page, "no")
    click_act(page, "exam-submit")
    click_act(page, "exam-submit")
    expect(page.locator(".tstats")).to_contain_text("超時")
    assert total_attempts(stored(page, CID)) == 2


def test_timeup_practice_counts_answers(ctx, workbook):
    page = ctx.new_page()
    page.clock.install()
    open_wb(ctx, workbook("basic-v1"), page)
    page.locator('[data-recall="0"]').click()
    page.locator('[data-timer="down"]').click()
    click_act(page, "start")
    pick_text(page, "yes")
    click_act(page, "next")
    page.clock.fast_forward(HOUR)
    page.clock.run_for(1000)
    expect(page.locator(".halt.timeup")).to_contain_text("還有 2 題沒作答")
    click_act(page, "finish")
    expect(page.locator(".tstats")).to_contain_text("有 2 題沒作答")


# ---------- B2 ----------

def fill_value(page):
    return page.locator("#abbr-in").input_value()


def test_unsent_input_stays_with_its_own_question(ctx, workbook):
    page = open_wb(ctx, workbook("input-3"))
    set_count(page, 0)
    click_act(page, "start")
    q1 = qnum(page)
    page.locator("#abbr-in").fill("first input")
    click_act(page, "skip-next")
    q2 = qnum(page)
    assert fill_value(page) == "", "第二題不能帶入第一題沒送出的文字"
    page.locator("#abbr-in").fill("second input")
    click_act(page, "go-prev")
    assert qnum(page) == q1 and fill_value(page) == "first input"
    click_act(page, "skip-next")
    assert qnum(page) == q2 and fill_value(page) == "second input"
    click_act(page, "skip-next")
    assert fill_value(page) == "", "第三題是空的"


def test_new_session_does_not_prefill_old_text(ctx, workbook):
    page = open_wb(ctx, workbook("input-3"))
    page.locator('#app [data-q="1"]').first.click()
    page.locator("#abbr-in").fill("zzz sent")
    click_act(page, "abbr-submit")
    expect(page.locator("#fbh")).to_be_visible()
    click_act(page, "next")
    page.locator('#app [data-q="2"]').first.click()
    page.locator("#abbr-in").fill("not sent")
    home(page)
    for n in (1, 2):
        page.locator(f'#app [data-q="{n}"]').first.click()
        assert fill_value(page) == "", f"重新開始第 {n} 題不能預填上次的輸入"
        home(page)


def test_abbr_drafts_and_recall_guess(ctx, workbook):
    # 縮寫題（範例題庫）
    page = open_wb(ctx, workbook("example"))
    page.locator('[data-qtype="abbr"]').click()
    set_count(page, 0)
    click_act(page, "start")
    page.locator("#abbr-in").fill("draft one")   # 不送出
    click_act(page, "skip-next")
    assert fill_value(page) == ""
    page.locator("#abbr-in").fill("draft two")
    click_act(page, "go-prev")
    assert fill_value(page) == "draft one"
    page.locator("#abbr-in").fill("sent text")
    click_act(page, "abbr-submit")
    home(page)
    click_act(page, "discard")
    click_act(page, "start")
    for _ in range(3):
        assert fill_value(page) == "", f"新的一回不能帶入上次的文字（{heading(page)}）"
        click_act(page, "skip-next")

    # 先回想再看選項（basic-v1 預設開著）
    p2 = open_wb(ctx, workbook("basic-v1"))
    click_act(p2, "start")
    g1 = qnum(p2)
    p2.locator("#guess").fill("my guess")
    click_act(p2, "skip-next")
    assert p2.locator("#guess").input_value() == ""
    click_act(p2, "go-prev")
    assert qnum(p2) == g1 and p2.locator("#guess").input_value() == "my guess"
    click_act(p2, "reveal")
    expect(p2.locator(".yourguess")).to_contain_text("my guess")
    home(p2)
    click_act(p2, "discard")
    p2.locator(f'#app [data-q="{g1}"]').first.click()
    assert p2.locator("#guess").input_value() == "", "顯示選項後，重開同一題不能帶入上次寫的想法"


# ---------- B3 ----------

def test_submit_confirmation_does_not_carry_over(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    exam_mode(page)
    click_act(page, "start")
    click_act(page, "exam-submit")
    expect(page.locator('[data-act="exam-submit"]')).to_contain_text("再按一次交卷")
    home(page)
    click_act(page, "start")
    click_act(page, "replace-go")          # A1：明確放棄原回合
    expect(page.locator('[data-act="exam-submit"]')).to_have_text("交卷")
    click_act(page, "exam-submit")
    expect(page.locator('[data-act="exam-submit"]')).to_contain_text("再按一次交卷")
    assert stored(page, CID)["session"].get("submitted") is not True, "新的一回要重新確認，按一次不能交卷"

    # 放棄後重新開始也一樣
    home(page)
    click_act(page, "discard")
    click_act(page, "start")
    expect(page.locator('[data-act="exam-submit"]')).to_have_text("交卷")


def test_rapid_submit_records_once(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    exam_mode(page)
    click_act(page, "start")
    pick_text(page, "yes")
    page.evaluate("""() => { for (let i = 0; i < 4; i++){ const b = document.querySelector('[data-act="exam-submit"]'); if (b) b.click(); } }""")
    expect(page.locator("h1")).to_contain_text("模擬考成績")
    assert total_attempts(stored(page, CID)) == 1


def test_armed_timer_from_old_session_does_not_disarm_new(ctx, workbook):
    page = ctx.new_page()
    page.clock.install()
    open_wb(ctx, workbook("basic-v1"), page)
    exam_mode(page)
    click_act(page, "start")
    click_act(page, "exam-submit")
    home(page)
    click_act(page, "start")
    click_act(page, "replace-go")
    page.clock.run_for(3000)
    click_act(page, "exam-submit")
    page.clock.run_for(2500)                # 舊回合的 5 秒到期，不能影響新回合剛按下的確認
    expect(page.locator('[data-act="exam-submit"]')).to_contain_text("再按一次交卷")
    page.clock.run_for(3000)                # 新回合自己的 5 秒到期才取消
    expect(page.locator('[data-act="exam-submit"]')).to_have_text("交卷")


# ---------- B4 ----------

def nav_cur(page):
    return page.locator(".navc.cur")


def test_exam_input_updates_progress_and_keeps_focus(ctx, workbook):
    page = open_wb(ctx, workbook("input-3"))
    exam_mode(page)
    click_act(page, "start")
    box = page.locator("#exam-abbr")
    box.click()
    page.keyboard.type("Ja")
    expect(page.locator(".gtag")).to_contain_text("已作答 1 / 3 題")
    assert "33%" in page.locator(".pbar span").get_attribute("style")
    assert "已作答" in nav_cur(page).get_attribute("aria-label")
    assert page.evaluate("document.activeElement.id") == "exam-abbr"
    assert page.evaluate("document.activeElement.selectionStart") == 2

    page.keyboard.press("ArrowLeft")       # 輸入框裡的方向鍵移動游標，不換題
    assert page.evaluate("document.activeElement.selectionStart") == 1
    expect(page.locator(".prog")).to_have_text("1 / 3")

    page.keyboard.press("End")
    page.keyboard.press("Backspace")
    page.keyboard.press("Backspace")
    expect(page.locator(".gtag")).to_contain_text("已作答 0 / 3 題")
    assert "未作答" in nav_cur(page).get_attribute("aria-label")
    assert "width:0%" in page.locator(".pbar span").get_attribute("style").replace(" ", "")

    page.keyboard.type("   ")
    expect(page.locator(".gtag")).to_contain_text("已作答 0 / 3 題")
    assert "未作答" in nav_cur(page).get_attribute("aria-label")
    assert page.evaluate("document.activeElement.id") == "exam-abbr"


def test_exam_input_ime_composition(ctx, workbook):
    page = open_wb(ctx, workbook("input-3"))
    exam_mode(page)
    click_act(page, "start")
    page.locator("#exam-abbr").click()
    cdp = ctx.new_cdp_session(page)
    cdp.send("Input.imeSetComposition", {"text": "ㄓ", "selectionStart": 1, "selectionEnd": 1})
    cdp.send("Input.imeSetComposition", {"text": "ㄓㄨㄥ", "selectionStart": 3, "selectionEnd": 3})
    assert page.evaluate("document.activeElement.id") == "exam-abbr"
    cdp.send("Input.insertText", {"text": "中"})
    assert page.locator("#exam-abbr").input_value() == "中"
    expect(page.locator(".gtag")).to_contain_text("已作答 1 / 3 題")
    assert page.evaluate("document.activeElement.id") == "exam-abbr"
    s = stored(page, "qa-mock-type3")["session"]
    assert s["picks"][str(s["ids"][0])] == "中"


def test_arrow_keys_after_number_pick(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    exam_mode(page)
    click_act(page, "start")
    page.locator("#qh").focus()
    page.keyboard.press("1")
    assert page.evaluate("document.activeElement.classList.contains('opt')"), "按數字後焦點在選項上"
    page.keyboard.press("Enter")          # 按鈕本來的 Enter：再按一次同一個選項，不換題
    expect(page.locator(".prog")).to_have_text("1 / 3")
    page.keyboard.press("ArrowRight")
    expect(page.locator(".prog")).to_have_text("2 / 3")
    page.locator("button.opt").first.focus()
    page.keyboard.press("ArrowLeft")
    expect(page.locator(".prog")).to_have_text("1 / 3")


def test_practice_arrow_keys_from_option(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    page.locator('[data-recall="0"]').click()
    click_act(page, "start")
    page.locator("button.opt").first.focus()
    page.keyboard.press("ArrowRight")     # 還沒作答時 → 跳過這題（文件寫的）
    expect(page.locator(".prog")).to_have_text("2 / 3")
    page.locator("button.opt").first.focus()
    page.keyboard.press("ArrowLeft")
    expect(page.locator(".prog")).to_have_text("1 / 3")
