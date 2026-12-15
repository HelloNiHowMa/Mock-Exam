"""操作練習簿畫面的小工具。只透過按鈕、輸入框和 localStorage 讀寫，預期值都寫死在測試裡，不呼叫引擎的函式來算答案。"""
import json
import re

from playwright.sync_api import expect


def open_wb(ctx, url, page=None):
    page = page or ctx.new_page()
    page.goto(url)
    page.wait_for_selector("h1")
    return page


def key(cid):
    return f"{cid}-progress-v1"


def stored(page, cid):
    return page.evaluate("k => JSON.parse(localStorage.getItem(k) || 'null')", key(cid))


def put_state(page, cid, state):
    page.evaluate("([k, v]) => localStorage.setItem(k, JSON.stringify(v))", [key(cid), state])


def click_act(page, act, **data):
    sel = f'[data-act="{act}"]' + "".join(f'[data-{k}="{v}"]' for k, v in data.items())
    page.locator(sel).first.click()


def exam_mode(page, on=True):
    page.locator(f'[data-exam="{1 if on else 0}"]').click()


def set_count(page, val):
    page.locator(f'[data-count="{val}"]').click()


def pick_text(page, text):
    """點選項文字剛好是 text 的選項（選項字母會打亂，所以用文字找）。"""
    page.locator("button.opt", has=page.locator(".otext", has_text=re.compile(f"^{re.escape(text)}$"))).first.click()


def picked_texts(page):
    return sorted(page.locator("button.opt.picked .otext").all_inner_texts())


def heading(page):
    return page.locator("#qh").inner_text().strip()


def qnum(page):
    m = re.search(r"第 (\d+) 題", heading(page))
    return int(m.group(1)) if m else None


def exam_total(page):
    return page.locator('[data-act="exam-goto"]').count()


def exam_goto_q(page, n):
    """模擬考裡跳到第 n 題（題序是打亂的，逐格找）。找不到時回傳 False。"""
    if qnum(page) == n:
        return True
    for i in range(exam_total(page)):
        page.locator(f'[data-act="exam-goto"][data-i="{i}"]').click()
        if qnum(page) == n:
            return True
    return False


def home(page):
    """從作答畫面回主頁（按「結束練習」）。"""
    page.locator('[data-act="quit"]').click()
    page.wait_for_selector("h1")


def export_backup(page):
    """主頁最下方「備份作答紀錄」→ 下載備份檔，回傳檔案內容（文字）。"""
    if not page.locator('[data-act="bk-dl"]').count():
        page.locator('[data-act="bk-toggle"]').click()
    with page.expect_download() as dl:
        page.locator('[data-act="bk-dl"]').click()
    path = dl.value.path()
    with open(path, encoding="utf-8") as f:
        return f.read()


def load_backup_text(page, text):
    """把備份內容貼進匯入欄位、按「讀取貼上的內容」，回傳預覽區的文字。"""
    if not page.locator("#bk-paste").count():
        page.locator('[data-act="bk-toggle"]').click()
    page.locator("#bk-paste").fill(text)
    page.locator('[data-act="bk-read"]').click()
    page.wait_for_selector(".bk-preview")
    return page.locator(".bk-preview").inner_text()


def load_backup_file(page, path):
    if not page.locator("#bk-paste").count():
        page.locator('[data-act="bk-toggle"]').click()
    page.locator("input[data-bkfile]").set_input_files(str(path))
    page.wait_for_selector(".bk-preview")
    return page.locator(".bk-preview").inner_text()


def reset_all(page):
    page.locator('[data-act="reset"]').click()
    page.locator('[data-act="reset"]').click()
    expect(page.locator('[data-act="reset"]')).to_have_text("清除所有進度")


def backup_json(obj):
    return json.dumps(obj, ensure_ascii=False)
