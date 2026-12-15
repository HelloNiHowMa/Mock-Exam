"""A1：開新練習不能直接蓋掉還沒交卷的模擬考。

重現（修正前）：basic-v1 開 3 題模擬考，答 1 題、跳下一題、結束練習；主頁顯示已作答 1/3。
點「考我一題」再退出，原考卷被換成單題練習，localStorage 的 session.mode 變成 lucky。
"""
import pytest
from playwright.sync_api import expect

from helpers import (click_act, exam_mode, heading, home, open_wb, pick_text, picked_texts, stored)

CID = "qa-mock-basic"


def start_unsubmitted_exam(page, timer="up"):
    """模擬考、正計時，答第一個出現的題目（選 yes），跳到下一題後結束練習。"""
    exam_mode(page)
    page.locator(f'[data-timer="{timer}"]').click()
    click_act(page, "start")
    pick_text(page, "yes")
    click_act(page, "exam-next")
    page.wait_for_timeout(1100)   # 讓已用時間大於 0，之後比對有沒有被改掉
    home(page)
    expect(page.locator("section.resume")).to_contain_text("已作答 1 / 3 題")
    s = stored(page, CID)["session"]
    assert s["exam"] is True and s["mode"] == "all" and len(s["ids"]) == 3 and s["i"] == 1
    assert len(s["picks"]) == 1
    return s


ASK = "#replace-ask"


def test_lucky_does_not_replace_unsubmitted_exam(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    before = start_unsubmitted_exam(page)

    click_act(page, "lucky")
    assert stored(page, CID)["session"] == before, "考我一題不能在確認前改寫未交卷的模擬考"
    expect(page.locator(ASK)).to_be_visible()
    expect(page.locator(ASK)).to_contain_text("模擬考")

    # 取消：留在主頁，舊回合原封不動；重新整理後續答，題序、選項順序、選擇、位置、已用時間都一樣
    click_act(page, "replace-cancel")
    expect(page.locator(ASK)).to_have_count(0)
    assert stored(page, CID)["session"] == before
    page.reload()
    page.wait_for_selector("h1")
    assert stored(page, CID)["session"] == before
    click_act(page, "resume")
    expect(page.locator(".prog")).to_have_text("2 / 3")
    click_act(page, "exam-prev")
    assert picked_texts(page) == ["yes"]
    home(page)
    after = stored(page, CID)["session"]
    for k in ("ids", "orders", "picks", "mode", "exam"):
        assert after[k] == before[k], k
    assert after["timer"]["used"] >= before["timer"]["used"] > 0

    # 繼續原回合
    click_act(page, "lucky")
    click_act(page, "replace-keep")
    expect(page.locator(".gtag").first).to_contain_text("模擬考")
    assert stored(page, CID)["session"]["ids"] == before["ids"]
    home(page)

    # 明確放棄才開始新回合
    click_act(page, "lucky")
    click_act(page, "replace-go")
    s = stored(page, CID)["session"]
    assert s["mode"] == "lucky" and len(s["ids"]) == 1


@pytest.mark.parametrize("entry,mode", [("map", "single"), ("start", "all")])
def test_other_entries_ask_first(ctx, workbook, entry, mode):
    page = open_wb(ctx, workbook("basic-v1"))
    before = start_unsubmitted_exam(page)
    if entry == "map":
        page.locator('#app [data-q="2"]').first.click()
    else:
        click_act(page, "start")
    assert stored(page, CID)["session"] == before
    expect(page.locator(ASK)).to_be_visible()
    click_act(page, "replace-go")
    s = stored(page, CID)["session"]
    assert s["mode"] == mode
    if entry == "map":
        assert s["ids"] == [2] and not s.get("exam")
    else:
        assert s["exam"] is True and s["picks"] == {} and len(s["ids"]) == 3


def test_full_set_entry_and_back(ctx, workbook):
    page = open_wb(ctx, workbook("full-3"))
    cid = "qa-mock-full-3"
    exam_mode(page)
    click_act(page, "start")
    pick_text(page, "yes")
    home(page)
    before = stored(page, cid)["session"]
    page.locator('[data-full="A"]').click()
    assert stored(page, cid)["session"] == before
    click_act(page, "replace-go")
    s = stored(page, cid)["session"]
    assert s["full"] == "A" and len(s["ids"]) == 3 and s["picks"] == {}
    pick_text(page, "yes")
    home(page)
    full = stored(page, cid)["session"]
    click_act(page, "start")
    assert stored(page, cid)["session"] == full
    click_act(page, "replace-cancel")
    assert stored(page, cid)["session"] == full


def test_single_question_exam_is_protected(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    page.locator('[data-recall="0"]').click()
    # 先把第 1 題答錯，讓「錯題複習」剛好只有 1 題
    page.locator('#app [data-q="1"]').first.click()
    pick_text(page, "no")
    click_act(page, "next")
    page.locator('[data-scope="review"]').click()
    exam_mode(page)
    click_act(page, "start")
    assert heading(page) == "第 1 題"
    pick_text(page, "yes")
    home(page)
    before = stored(page, CID)["session"]
    assert before["exam"] and before["ids"] == [1]
    expect(page.locator("section.resume")).to_contain_text("已作答 1 / 1 題")

    click_act(page, "lucky")
    assert stored(page, CID)["session"] == before
    expect(page.locator(ASK)).to_be_visible()
    click_act(page, "replace-cancel")

    daily = page.locator('[data-act="daily"]')
    if daily.is_enabled():
        daily.click()
    assert stored(page, CID)["session"] == before, "每日一題也要用同一套檢查"

    page.locator('#app [data-q="2"]').first.click()
    assert stored(page, CID)["session"] == before
    click_act(page, "replace-cancel")


def test_finished_flows_need_no_confirm(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    page.locator('[data-recall="0"]').click()

    # 每日一題換一題（要在題目都還沒做過時測，換題只換成沒做過的題目）
    click_act(page, "daily")
    d0 = stored(page, CID)["session"]["ids"]
    click_act(page, "daily-swap")
    expect(page.locator(ASK)).to_have_count(0)
    s = stored(page, CID)["session"]
    assert s["mode"] == "daily" and s["ids"] != d0
    home(page)

    # 考我一題 →「再來一題」
    click_act(page, "lucky")
    first = stored(page, CID)["session"]["ids"]
    pick_text(page, "yes")
    click_act(page, "next")
    expect(page.locator(ASK)).to_have_count(0)
    s = stored(page, CID)["session"]
    assert s["mode"] == "lucky" and s["ids"] != first
    pick_text(page, "yes")
    click_act(page, "home")

    # 交卷後重練
    exam_mode(page)
    click_act(page, "start")
    click_act(page, "exam-submit")
    click_act(page, "exam-submit")
    click_act(page, "retry-wrong")
    expect(page.locator(ASK)).to_have_count(0)
    assert stored(page, CID)["session"]["mode"] == "retry"
