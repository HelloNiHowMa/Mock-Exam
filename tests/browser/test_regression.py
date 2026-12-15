"""每批都要跑的既有功能回歸：大量題目的續答、七種題型的作答和交卷後檢討。"""
from playwright.sync_api import expect

from helpers import click_act, exam_mode, heading, home, open_wb, pick_text, picked_texts, set_count, stored


def test_scale_604_resume_position_and_picks(ctx, workbook):
    cid = "qa-mock-scale-604"
    page = open_wb(ctx, workbook("scale-604"))
    page.locator('[data-full="A"]').click()
    assert heading(page) == "A 卷第 1 題"
    pick_text(page, "yes")
    page.locator('[data-act="exam-goto"][data-i="603"]').click()
    assert heading(page) == "A 卷第 604 題"
    pick_text(page, "yes")
    home(page)
    expect(page.locator("section.resume")).to_contain_text("已作答 2 / 604 題")
    s = stored(page, cid)["session"]
    assert sorted(s["picks"]) == ["1", "604"] and s["i"] == 603

    page.reload()
    page.wait_for_selector("h1")
    click_act(page, "resume")
    assert heading(page) == "A 卷第 604 題"
    assert picked_texts(page) == ["yes"]
    click_act(page, "exam-submit")
    click_act(page, "exam-submit")
    expect(page.locator("h1")).to_contain_text("答對 2 / 604 題")
    expect(page.locator(".score")).to_contain_text("答錯 0 題、沒作答 602 題")   # C3 起分開寫答錯和沒作答


def test_example_bank_every_type_practice_giveup(ctx, workbook):
    page = open_wb(ctx, workbook("example"))
    page.locator('[data-recall="0"]').click()
    page.locator('[data-qtype="all"]').click()
    set_count(page, 0)
    click_act(page, "start")
    total = int(page.locator(".prog").inner_text().split("/")[1])
    assert total == 26
    for _ in range(total):
        btn = page.locator('[data-act="abbr-giveup"], [data-act="giveup"]').first
        btn.click()
        expect(page.locator("#fbh")).to_contain_text("直接看答案")
        click_act(page, "next")
    expect(page.locator("h1")).to_contain_text("這回答對 0 / 26 題")


def test_example_bank_exam_submit_and_review(ctx, workbook):
    page = open_wb(ctx, workbook("example"))
    exam_mode(page)
    set_count(page, 0)
    click_act(page, "start")
    total = page.locator('[data-act="exam-goto"]').count()
    assert total == 23   # 模擬考預設不出縮寫題
    click_act(page, "exam-submit")
    click_act(page, "exam-submit")
    expect(page.locator("h1")).to_contain_text(f"答對 0 / {total} 題")
    click_act(page, "exam-review")
    for i in range(total):
        expect(page.locator("#fbh")).to_be_visible()
        click_act(page, "next")
    expect(page.locator("h1")).to_contain_text(f"答對 0 / {total} 題")
