"""A4：寫不進 localStorage 時，畫面要說清楚還沒存好，並且能重試、能匯出。

重現（修正前）：讓 localStorage.setItem 丟出 QuotaExceededError，作答後主頁仍寫「進度存在這台裝置的瀏覽器裡」，
實際上什麼都沒寫進去。
"""
import json

from playwright.sync_api import expect

from conftest import FIX
from helpers import click_act, load_backup_file, open_wb, pick_text, stored

CID = "qa-mock-basic"
WARN = "#savewarn"

# setItem 依 window.__fail 丟出指定的 DOMException；讀取照常。
FAILING_SET = """
(() => {
  const orig = Storage.prototype.setItem;
  window.__fail = null;
  Storage.prototype.setItem = function(k, v){
    if (window.__fail) throw new DOMException("simulated", window.__fail);
    return orig.call(this, k, v);
  };
})();
"""

DENIED = """
Object.defineProperty(window, "localStorage", {configurable: true, get(){ throw new DOMException("denied", "SecurityError"); }});
"""


def raw_saved(page):
    return page.evaluate("k => { const v = Storage.prototype.getItem.call(localStorage, k); return v ? JSON.parse(v) : null; }",
                         f"{CID}-progress-v1")


def cell_class(page, n):
    return page.locator(f'#app [data-q="{n}"]').first.get_attribute("class")


def test_quota_error_is_shown_and_retry_saves(ctx, workbook):
    page = ctx.new_page()
    page.add_init_script(FAILING_SET)
    open_wb(ctx, workbook("basic-v1"), page)
    page.locator('[data-recall="0"]').click()
    expect(page.locator("#sync")).to_contain_text("存在這台裝置的瀏覽器")
    expect(page.locator(WARN)).to_have_count(0)

    page.evaluate("window.__fail = 'QuotaExceededError'")
    page.locator('#app [data-q="1"]').first.click()
    pick_text(page, "yes")
    expect(page.locator(WARN)).to_be_visible()
    expect(page.locator(WARN)).to_contain_text("沒有存進")
    click_act(page, "next")

    # 主頁：本機狀態不能再說「已存在瀏覽器」，記憶體裡的進度照常顯示
    expect(page.locator("#sync")).not_to_contain_text("進度存在這台裝置的瀏覽器裡")
    expect(page.locator(WARN)).to_contain_text("沒有存進")
    assert "s-green" in cell_class(page, 1)
    saved = raw_saved(page)
    assert not saved or "1" not in saved["stats"]

    # 匯出：打開備份區
    click_act(page, "save-export")
    expect(page.locator('[data-act="bk-dl"]')).to_be_visible()

    # 空間恢復後重試
    page.evaluate("window.__fail = null")
    click_act(page, "save-retry")
    expect(page.locator(WARN)).to_have_count(0)
    expect(page.locator("#sync")).to_contain_text("存在這台裝置的瀏覽器")
    assert raw_saved(page)["stats"]["1"]["c"] == 1

    page.reload()
    page.wait_for_selector("h1")
    assert "s-green" in cell_class(page, 1)


def test_storage_access_denied_from_start(ctx, workbook):
    page = ctx.new_page()
    page.add_init_script(DENIED)
    open_wb(ctx, workbook("basic-v1"), page)
    expect(page.locator(WARN)).to_be_visible()
    expect(page.locator(WARN)).to_contain_text("不允許")
    expect(page.locator("#sync")).not_to_contain_text("進度存在這台裝置的瀏覽器裡")
    page.locator('[data-recall="0"]').click()
    page.locator('#app [data-q="2"]').first.click()
    pick_text(page, "no")
    expect(page.locator(WARN)).to_be_visible()


def test_import_then_write_failure(ctx, workbook):
    page = ctx.new_page()
    page.add_init_script(FAILING_SET)
    open_wb(ctx, workbook("basic-v1"), page)
    page.evaluate("window.__fail = 'QuotaExceededError'")
    load_backup_file(page, FIX / "backups" / "basic-v1-progress.json")
    click_act(page, "bk-confirm")
    expect(page.locator("#bk-msg")).to_contain_text("沒有存進")
    expect(page.locator(WARN)).to_be_visible()
    assert raw_saved(page) is None
    page.evaluate("window.__fail = null")
    click_act(page, "save-retry")
    expect(page.locator(WARN)).to_have_count(0)
    assert raw_saved(page)["session"]["ids"] == [2, 1, 3]


def test_ai_note_failure_mentions_backup_limit(ctx, workbook):
    page = ctx.new_page()
    page.add_init_script(FAILING_SET)
    open_wb(ctx, workbook("basic-v1"), page)
    page.evaluate("window.__fail = 'QuotaExceededError'")
    page.evaluate("saveAiLocal()")   # 寫入 AI 解析的那一步，只用來觸發失敗
    expect(page.locator(WARN)).to_contain_text("AI 解析")
    expect(page.locator(WARN)).to_contain_text("備份檔")


SYNCED = """
window.__remote = {doc: null};
window.claude = {use: async cap => {
  if (cap === "db") return {doc: path => ({
    get: async () => path.endsWith("-progress") && window.__remote.doc ? {exists: true, data: () => window.__remote.doc} : {exists: false, data: () => null},
    set: async v => { if (path.endsWith("-progress")) window.__remote.doc = JSON.parse(JSON.stringify(v)); }
  })};
  if (cap === "user") return {id: async () => "u1"};
  return null;
}};
"""


def test_local_and_account_status_are_separate(ctx, workbook):
    page = ctx.new_page()
    page.add_init_script(FAILING_SET)
    page.add_init_script(SYNCED)
    open_wb(ctx, workbook("basic-v1"), page)
    expect(page.locator("#sync")).to_contain_text("同步到你的 Claude 帳號")
    page.evaluate("window.__fail = 'QuotaExceededError'")
    page.locator('[data-recall="0"]').click()
    page.locator('#app [data-q="1"]').first.click()
    pick_text(page, "yes")
    click_act(page, "next")
    expect(page.locator("#sync-local")).to_contain_text("沒有存進")
    expect(page.locator("#sync-remote")).to_contain_text("帳號")
    page.wait_for_function("() => window.__remote.doc && window.__remote.doc.stats && window.__remote.doc.stats['1']")
