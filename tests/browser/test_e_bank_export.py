"""E：主頁「匯出題庫」（引擎版本 2026-12-20 起）。

1. 匯出的檔案裡，bank 和 images 要和練習簿的兩個資料區塊一字不差（不是 loadBank 整理過的版本），
   build.py --bank 直接拿它重新產生的練習簿，資料區塊和原本的一樣；--extract 拆回的 bank.json、images.json 也一樣。
2. 作答者在頁面上新增的補充題和自訂題組：有的時候才出現勾選框、預設勾選；刪掉的不帶；取消勾選就不帶。
   它們放在 extras、extraGroups，不併進 bank；--extract 另外寫成 extras.json，--bank 不放進練習簿並提醒。匯出不改作答紀錄。
3. config.bankExport 是 false 時沒有按鈕；寫錯（不是 true、false）時照常顯示並提醒。
4. 不能下載、不能寫入剪貼簿時，退到唯讀文字框；發佈在 Claude 時用 downloads 能力存檔。
"""
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

from playwright.sync_api import expect

from conftest import FIX, ROOT, TEMPLATE
from helpers import open_wb, put_state, stored

BUILD = ROOT / "scripts" / "build.py"
EXAMPLE = json.loads((ROOT / "assets" / "example-bank.json").read_text(encoding="utf-8"))
BASIC = json.loads((FIX / "banks" / "basic-v1.json").read_text(encoding="utf-8"))
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()


def build(*args):
    r = subprocess.run([sys.executable, str(BUILD), *map(str, args)], capture_output=True, text=True)
    out = r.stdout + r.stderr
    assert "Traceback" not in out, out
    return r.returncode, out


def blocks(html_path):
    t = Path(html_path).read_text(encoding="utf-8")
    get = lambda bid: json.loads(re.search(r'<script type="application/json" id="' + bid + r'">\n(.*?)\n</script>', t, re.S).group(1))
    return get("bank"), get("bank-images")


def open_panel(page):
    page.locator('[data-act="bx-toggle"]').click()
    expect(page.locator("#bankx")).to_be_visible()


def download(page):
    with page.expect_download() as dl:
        page.locator('[data-act="bx-dl"]').click()
    d = dl.value
    with open(d.path(), encoding="utf-8") as f:
        return d.suggested_filename, json.loads(f.read())


def test_export_equals_data_blocks_and_round_trips(ctx, workbook, tmp_path):
    url = workbook("example")
    page = open_wb(ctx, url)
    assert page.locator('[data-act="bk-toggle"]').count() == 1
    open_panel(page)
    text = page.locator("#bankx").inner_text()
    assert "目前題庫有 23 題、縮寫題 3 個、易混淆題組 2 組、情境題組 1 組、圖片 3 張" in text, text
    assert "一併匯出" not in text, "沒有補充題時不出現勾選框"
    assert page.locator("[data-bxextra]").count() == 0

    name, got = download(page)
    assert re.fullmatch(r"example-5gsa-bank-\d{8}\.json", name), name
    assert got["format"] == "mock-exam-bank" and got["formatVersion"] == 1
    assert got["engine"] == VERSION and got["id"] == "example-5gsa" and got["title"] == "5G SA 協定架構練習簿（範例）"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", got["exportedAt"])
    assert "extras" not in got and "extraGroups" not in got
    src_bank, src_imgs = blocks(unquote(urlparse(url).path))
    assert got["bank"] == src_bank == EXAMPLE, "bank 要和資料區塊、範例題庫一字不差"
    assert got["images"] == src_imgs and sorted(got["images"]) == ["lab-topo", "n3-blank", "n3-full"]
    expect(page.locator("#bx-msg")).to_contain_text("已開始下載 example-5gsa-bank-")

    exp = tmp_path / name
    exp.write_text(json.dumps(got, ensure_ascii=False), encoding="utf-8")
    code, out = build("--bank", exp, "--out", tmp_path / "again.html")
    assert code == 0, out
    assert "讀入練習簿匯出的題庫檔（引擎版本 " + VERSION in out, out
    assert "沒有放進練習簿" not in out, out
    assert blocks(tmp_path / "again.html") == (src_bank, src_imgs), "用匯出的檔案重新產生，資料區塊要和原本的一樣"

    code, out = build("--extract", exp, "--dump", tmp_path / "dump")
    assert code == 0, out
    assert "已從匯出的題庫檔" in out and "取出 23 題、縮寫 3 個、情境題組 1 組、圖片 3 張" in out, out
    assert json.loads((tmp_path / "dump" / "bank.json").read_text(encoding="utf-8")) == EXAMPLE
    assert json.loads((tmp_path / "dump" / "images.json").read_text(encoding="utf-8")) == src_imgs
    assert not (tmp_path / "dump" / "extras.json").exists()


def state_with_extras():
    return {"v": 1, "stats": {}, "marks": {}, "resetAt": 0, "prefs": {"recall": True, "t": 1}, "session": None, "updatedAt": 5,
            "extras": {
                "3": {"k": 3, "type": "fill", "q": "埠號？只寫數字", "ans": "2152", "alts": [], "cmp": "nocase", "e": "GTP-U", "flag": False, "t": 3},
                "1": {"k": 1, "q": "自己出的題", "o": ["甲", "乙"], "a": 1, "e": "因為乙", "flag": False, "t": 1},
                "2": {"k": 2, "del": True, "t": 2}},
            "groups": {"1": {"id": 1, "name": "我的題組", "qs": [1, 10001], "t": 4}, "2": {"id": 2, "del": True, "t": 5}}}


def test_user_extras_are_optional_and_kept_apart(ctx, workbook, tmp_path):
    page = open_wb(ctx, workbook("basic-v1"))
    put_state(page, "qa-mock-basic", state_with_extras())
    page.reload()
    page.wait_for_selector("h1")
    before = stored(page, "qa-mock-basic")
    open_panel(page)
    box = page.locator("[data-bxextra]")
    expect(box).to_be_checked()
    assert "一併匯出我在頁面上新增的補充題 2 題和自訂題組 1 組" in page.locator("#bankx").inner_text()

    _, got = download(page)
    assert got["bank"] == BASIC
    assert [x["k"] for x in got["extras"]] == [1, 3], "依編號排序，刪掉的不帶"
    assert got["extras"][1] == state_with_extras()["extras"]["3"], "照作答紀錄裡的格式原樣帶出去"
    assert [g["id"] for g in got["extraGroups"]] == [1]
    assert stored(page, "qa-mock-basic") == before, "匯出不能改到作答紀錄"

    exp = tmp_path / "with-extras.json"
    exp.write_text(json.dumps(got, ensure_ascii=False), encoding="utf-8")
    code, out = build("--extract", exp, "--dump", tmp_path / "dump")
    assert code == 0, out
    assert "補充題 2 題、自訂題組 1 組" in out and "extras.json" in out, out
    ex = json.loads((tmp_path / "dump" / "extras.json").read_text(encoding="utf-8"))
    assert [x["k"] for x in ex["extras"]] == [1, 3] and [g["id"] for g in ex["extraGroups"]] == [1]
    assert json.loads((tmp_path / "dump" / "bank.json").read_text(encoding="utf-8")) == BASIC

    code, out = build("--bank", exp, "--out", tmp_path / "wb.html")
    assert code == 0, out
    assert "補充題 2 題、自訂題組 1 組（extras、extraGroups），沒有放進練習簿" in out, out
    assert blocks(tmp_path / "wb.html")[0] == BASIC, "補充題不能混進題庫"

    box.uncheck()
    expect(page.locator("[data-bxextra]")).not_to_be_checked()
    _, got = download(page)
    assert "extras" not in got and "extraGroups" not in got
    assert got["bank"] == BASIC


def build_variant(tmp_path, name, **cfg):
    bank = json.loads(json.dumps(BASIC))
    bank["config"].update(cfg)
    src = tmp_path / f"{name}.json"
    src.write_text(json.dumps(bank, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / f"{name}.html"
    code, log = build("--bank", src, "--template", TEMPLATE, "--out", out, "--force")
    assert out.exists(), log
    return out.as_uri(), log


def test_bank_export_switch(ctx, tmp_path):
    url, _ = build_variant(tmp_path, "off", bankExport=False)
    page = open_wb(ctx, url)
    assert page.locator('[data-act="bx-toggle"]').count() == 0, "bankExport: false 時不顯示按鈕"
    assert page.locator('[data-act="bk-toggle"]').count() == 1
    assert page.locator(".bank-issues").count() == 0

    url, _ = build_variant(tmp_path, "on", bankExport=True)
    page = open_wb(ctx, url)
    assert page.locator('[data-act="bx-toggle"]').count() == 1

    url, log = build_variant(tmp_path, "bad", bankExport="no")
    assert "config.bankExport" in log, log
    page = open_wb(ctx, url)
    assert page.locator('[data-act="bx-toggle"]').count() == 1, "寫錯時照常顯示"
    expect(page.locator(".bank-issues")).to_contain_text("config.bankExport")


def test_copy_falls_back_to_textarea(ctx, workbook):
    page = ctx.new_page()
    page.add_init_script("""
      Object.defineProperty(navigator, 'clipboard', {value: {writeText: () => Promise.reject(new Error('denied'))}, configurable: true});
      document.execCommand = () => false;
    """)
    open_wb(ctx, workbook("basic-v1"), page)
    open_panel(page)
    page.locator('[data-act="bx-copy"]').click()
    expect(page.locator("#bx-msg")).to_contain_text("這裡不能直接寫入剪貼簿")
    ta = page.locator("#bx-out")
    expect(ta).to_be_focused()
    got = json.loads(ta.input_value())
    assert got["format"] == "mock-exam-bank" and got["bank"] == BASIC
    page.locator('[data-act="bx-toggle"]').click()
    assert page.locator("#bankx").count() == 0
    page.locator('[data-act="bx-toggle"]').click()
    assert page.locator("#bx-out").count() == 0 and page.locator("#bx-msg").count() == 0, "收起再打開時清掉上次的訊息和文字框"


def test_claude_downloads_capability(ctx, workbook):
    page = ctx.new_page()
    page.add_init_script("""
      window.__saved = null;
      window.claude = {use: name => name === 'downloads'
        ? Promise.resolve({save: async x => { window.__saved = x; }})
        : Promise.reject(new Error('no ' + name))};
    """)
    open_wb(ctx, workbook("basic-v1"), page)
    open_panel(page)
    page.locator('[data-act="bx-dl"]').click()
    expect(page.locator("#bx-msg")).to_contain_text("已下載 qa-mock-basic-bank-")
    saved = page.evaluate("window.__saved")
    assert re.fullmatch(r"qa-mock-basic-bank-\d{8}\.json", saved["filename"])
    assert json.loads(saved["data"])["bank"] == BASIC


def test_claude_without_downloads_offers_copy_only(ctx, workbook):
    page = ctx.new_page()
    page.add_init_script("window.claude = {use: name => Promise.reject(new Error('no ' + name))};")
    open_wb(ctx, workbook("basic-v1"), page)
    open_panel(page)
    assert page.locator('[data-act="bx-dl"]').count() == 0
    assert page.locator('[data-act="bx-copy"]').count() == 1
    assert "這裡不能直接下載檔案" in page.locator("#bankx").inner_text()
