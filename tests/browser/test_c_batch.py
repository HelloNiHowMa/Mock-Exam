"""C 批：統一成績和複習規則（規則經維護者確認，2026-12-15）。

C1 及格一律照答對比例判斷、不四捨五入（等於答對題數 ≥ 題數 × 及格線，無條件進位）；分數顯示到小數兩位。
   passCount 只決定要不要寫「這回要答對 N 題」。一般模擬考、整套模擬考、主頁按鈕一致。
C2 交卷成績不因檢討時的排除或改判而改變；成績頁另一行寫調整後的分數。主頁的「上次」和成績頁的主分數一致。
C3 沒作答算 0 分，成績頁分開寫答錯和沒作答；沒作答不記成答錯，不進錯題複習。

修正前的行為（dev 7baee12）：
- 35/44：一般模擬考「80%，達到」；整套模擬考「80%，未達」；主頁「80%，未及格」。
- 整卷 2/3 交卷後排除唯一錯題：成績頁變成 2/2、100% 及格，主頁仍是 2/3 未及格。
- 答對 1、答錯 1、空白 1：成績頁只寫「有 1 題沒作答，算作答錯」。
"""
from playwright.sync_api import expect

from helpers import click_act, exam_mode, open_wb, set_count, stored, pick_text


def answer_all(page, plan):
    """照 plan 逐題作答（None 是不作答），最後交卷。"""
    for i, t in enumerate(plan):
        if t:
            pick_text(page, t)
        if i < len(plan) - 1:
            click_act(page, "exam-next")
    click_act(page, "exam-submit")
    click_act(page, "exam-submit")
    expect(page.locator("h1")).to_contain_text("成績")


def score(page):
    return page.locator(".score").inner_text()


def back_to_summary(page):
    for _ in range(60):
        if page.locator(".score").count():
            return
        click_act(page, "next")
    raise AssertionError("回不到成績頁")


# ---------- C1 ----------

def test_ordinary_exam_boundary_is_not_rounded(ctx, workbook):
    page = open_wb(ctx, workbook("threshold-44"))
    exam_mode(page)
    set_count(page, 0)
    click_act(page, "start")
    answer_all(page, ["yes"] * 35 + ["no"] * 9)
    expect(page.locator("h1")).to_contain_text("答對 35 / 44 題")
    assert "79.55%" in score(page) and "未達參考及格線 80%" in score(page), score(page)
    assert "這回要答對" not in score(page), "passCount 沒開時不寫題數"

    click_act(page, "home")
    set_count(page, 0)
    click_act(page, "start")
    answer_all(page, ["yes"] * 36 + ["no"] * 8)
    assert "81.82%" in score(page) and "達到參考及格線 80%" in score(page), score(page)


def test_full_exam_and_home_use_same_rule(ctx, workbook):
    page = open_wb(ctx, workbook("threshold-44"))
    page.locator('[data-full="A"]').click()
    answer_all(page, ["yes"] * 35 + ["no"] * 9)
    assert "79.55%" in score(page) and "未達參考及格線 80%" in score(page) and "這回要答對 36 題" in score(page), score(page)
    click_act(page, "home")
    expect(page.locator('[data-full="A"] .fn')).to_have_text("上次 35 / 44（79.55%，未及格）")


def test_exact_boundary_with_pass_count(ctx, workbook):
    page = open_wb(ctx, workbook("threshold-40"))
    exam_mode(page)
    set_count(page, 0)
    click_act(page, "start")
    answer_all(page, ["yes"] * 32 + ["no"] * 8)
    assert "得分 80%" in score(page) and "達到參考及格線 80%" in score(page) and "這回要答對 32 題" in score(page), score(page)
    click_act(page, "home")
    set_count(page, 0)
    click_act(page, "start")
    answer_all(page, ["yes"] * 31 + ["no"] * 9)
    assert "77.5%" in score(page) and "未達參考及格線 80%" in score(page), score(page)


# ---------- C2 ----------

def test_exclusion_keeps_submitted_score(ctx, workbook):
    page = open_wb(ctx, workbook("full-3"))
    page.locator('[data-full="A"]').click()
    answer_all(page, ["yes", "yes", "no"])
    expect(page.locator("h1")).to_contain_text("答對 2 / 3 題")
    before = score(page)
    assert "66.67%" in before and "未達" in before
    expect(page.locator(".adj")).to_have_count(0)

    page.locator(".wl .wrow").first.click()
    click_act(page, "exclude")
    back_to_summary(page)
    expect(page.locator("h1")).to_contain_text("答對 2 / 3 題")
    assert score(page) == before, "交卷成績不因排除而改變"
    expect(page.locator(".adj")).to_contain_text("2 / 2 題")
    expect(page.locator(".adj")).to_contain_text("100%")
    expect(page.locator(".wl")).to_contain_text("不列入紀錄")   # 排除的那題仍在清單裡，可以再檢討

    click_act(page, "home")
    expect(page.locator('[data-full="A"] .fn')).to_have_text("上次 2 / 3（66.67%，未及格）")
    assert stored(page, "qa-mock-full-3")["prefs"]["fullRes"]["A"]["r"] == 2


def test_undo_exclusion_and_exclude_all(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    exam_mode(page)
    click_act(page, "start")
    answer_all(page, ["yes", "no", "no"])
    for i in range(3):
        click_act(page, "exam-review", i=i)
        click_act(page, "exclude")
        back_to_summary(page)
    expect(page.locator(".adj")).to_contain_text("沒有可計分的題目")
    assert "33.33%" in score(page) and "未達" in score(page), "交卷成績照舊"
    first = page.locator("h1").inner_text()

    for i in range(3):   # 全部改回列入紀錄
        click_act(page, "exam-review", i=i)
        click_act(page, "exclude")
        back_to_summary(page)
    expect(page.locator(".adj")).to_have_count(0)
    assert page.locator("h1").inner_text() == first


def test_fill_override_shown_as_adjustment(ctx, workbook):
    page = open_wb(ctx, workbook("input-3"))
    exam_mode(page)
    click_act(page, "start")
    for i in range(3):
        page.locator("#exam-abbr").fill("wrong")
        if i < 2:
            click_act(page, "exam-next")
    click_act(page, "exam-submit")
    click_act(page, "exam-submit")
    expect(page.locator("h1")).to_contain_text("答對 0 / 3 題")
    page.locator(".wl .wrow").first.click()
    click_act(page, "abbr-override")
    back_to_summary(page)
    expect(page.locator("h1")).to_contain_text("答對 0 / 3 題")
    expect(page.locator(".adj")).to_contain_text("改判")
    expect(page.locator(".adj")).to_contain_text("1 / 3 題")


# ---------- C3 ----------

def test_unanswered_shown_separately_and_not_recorded_wrong(ctx, workbook):
    page = open_wb(ctx, workbook("basic-v1"))
    exam_mode(page)
    click_act(page, "start")
    answer_all(page, ["yes", "no", None])
    expect(page.locator("h1")).to_contain_text("答對 1 / 3 題")
    assert "33.33%" in score(page)
    assert "答錯 1 題" in score(page) and "沒作答 1 題" in score(page), score(page)
    expect(page.locator('[data-act="retry-wrong"]')).to_have_text("再練答錯和沒作答的 2 題")
    st = stored(page, "qa-mock-basic")
    assert len(st["stats"]) == 2, "沒作答的題目不記成答錯"

    click_act(page, "home")
    expect(page.locator('[data-scope="review"]')).to_contain_text("1")
    expect(page.locator('[data-scope="fresh"]')).to_contain_text("1")
    page.locator('[data-scope="review"]').click()
    expect(page.locator(".scope-note")).to_contain_text("沒作答")
