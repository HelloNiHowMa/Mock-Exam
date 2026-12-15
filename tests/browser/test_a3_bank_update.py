"""A3：題庫更新後續答，暫答要照內容對回去；對不上時清掉那一題、提示重答，不能猜。

重現（修正前）：basic-v1 模擬考在 Q1 選 yes、退出並匯出。basic-v2 的 Q1 選項改成 ["no","yes"]、正解改成 1。
乾淨的瀏覽器匯入舊備份續答，畫面變成已選 no，直接交卷會判錯。
"""
from pathlib import Path

from playwright.sync_api import expect

from conftest import FIX
from helpers import (click_act, exam_goto_q, exam_mode, exam_total, export_backup, home, load_backup_file,
                     load_backup_text, open_wb, pick_text, picked_texts, set_count, stored)

CID = "qa-mock-basic"
NOTE = ".qvnote"


def new_ctx(browser):
    c = browser.new_context(accept_downloads=True)
    c.route("**/*", lambda route: route.continue_() if route.request.url.startswith("file:") else route.abort())
    return c


def submit(page):
    click_act(page, "exam-submit")
    click_act(page, "exam-submit")
    return page.locator("h1").inner_text()


def test_legacy_backup_into_updated_bank(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v2"))
    preview = load_backup_file(page, FIX / "backups" / "basic-v1-progress.json")
    assert "無法確認" in preview and "1 題" in preview, preview
    click_act(page, "bk-confirm")
    click_act(page, "resume")
    assert exam_goto_q(page, 1)
    assert picked_texts(page) == [], "舊備份沒有題目內容可比對，不能沿用原本的選項編號"
    expect(page.locator(NOTE)).to_contain_text("重新作答")
    assert "1" not in (stored(page, CID)["session"].get("picks") or {})
    pick_text(page, "yes")
    expect(page.locator(NOTE)).to_have_count(0)
    assert "答對 1 / 3 題" in submit(page)


def test_new_backup_maps_reordered_options(ctx, browser, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    exam_mode(page)
    click_act(page, "start")
    assert exam_goto_q(page, 1)
    pick_text(page, "yes")
    assert exam_goto_q(page, 2)
    pick_text(page, "no")
    home(page)
    backup = export_backup(page)

    c2 = new_ctx(browser)
    try:
        p2 = open_wb(c2, workbook("basic-v2"))
        preview = load_backup_text(p2, backup)
        assert "無法確認" not in preview
        click_act(p2, "bk-confirm")
        click_act(p2, "resume")
        assert exam_goto_q(p2, 1)
        assert picked_texts(p2) == ["yes"]
        expect(p2.locator(NOTE)).to_have_count(0)
        assert exam_goto_q(p2, 2)
        assert picked_texts(p2) == ["no"]
        assert "答對 1 / 3 題" in submit(p2)
    finally:
        c2.close()


def test_local_page_update_maps_reordered_options(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    exam_mode(page)
    click_act(page, "start")
    assert exam_goto_q(page, 1)
    pick_text(page, "yes")
    home(page)
    open_wb(ctx, workbook("basic-v2"), page)
    click_act(page, "resume")
    assert exam_goto_q(page, 1)
    assert picked_texts(page) == ["yes"]
    assert "答對 1 / 3 題" in submit(page)


def snapshot(page, n):
    if n in (7,):
        return page.locator("#dnd .dtext").all_inner_texts()
    if n == 8:
        return sorted(zip(page.locator("#dnd .mleft").all_inner_texts(), page.locator("#dnd .dtext").all_inner_texts()))
    if n == 9:
        return page.locator(".cls-slot").all_inner_texts()
    if n == 10:
        return page.locator("#exam-abbr").input_value()
    return picked_texts(page)


def test_cross_version_kinds(ctx, workbook):
    page = open_wb(ctx, workbook("kinds-v1"))
    exam_mode(page)
    set_count(page, 0)
    click_act(page, "start")
    assert exam_total(page) == 11
    picks = {1: ["beta"], 2: ["beta"], 3: ["alpha"], 4: ["maybe"], 5: ["gamma"], 6: ["green", "blue"], 11: ["alpha"]}
    seen = {}
    for n in range(1, 12):
        assert exam_goto_q(page, n), n
        if n in picks:
            for t in picks[n]:
                pick_text(page, t)
        elif n in (7, 8):
            page.locator('[data-act="mv-down"][data-pos="0"]').click()
        elif n == 9:
            page.locator('[data-act="cls-item"]').first.click()
            page.locator('[data-act="cls-slot"][data-k="0"]').click()
        elif n == 10:
            page.locator("#exam-abbr").fill("my text")
        seen[n] = snapshot(page, n)
    home(page)
    expect(page.locator("section.resume")).to_contain_text("已作答 11 / 11 題")

    open_wb(ctx, workbook("kinds-v2"), page)
    expect(page.locator("section.resume")).to_contain_text("已作答 8 / 10 題")
    click_act(page, "resume")
    assert exam_total(page) == 10, "撤回的第 11 題要從這一回拿掉，其餘保留"
    assert not exam_goto_q(page, 11)
    expected = {
        1: ["beta"],                   # 選項換順序：照內容對回去
        2: ["beta"],                   # 只改解析：不受影響
        3: ["alpha"],                  # 只改正解：保留原本選的內容，交卷時用新的正解判分
        4: [],                         # 選項文字改了：清掉、提示重答
        5: [],                         # 題型改了：清掉、提示重答
        6: ["blue", "green"],          # 複選換順序
        7: seen[7], 8: seen[8], 9: seen[9],   # 排序、配對、分類換順序：照內容對回去
        10: "my text",                 # 填空題的文字不受選項順序影響
    }
    for n, want in expected.items():
        assert exam_goto_q(page, n), n
        got = snapshot(page, n)
        assert got == want, f"第 {n} 題：{got!r} != {want!r}"
        if n in (4, 5):
            expect(page.locator(NOTE)).to_contain_text("重新作答")
        else:
            expect(page.locator(NOTE)).to_have_count(0)
