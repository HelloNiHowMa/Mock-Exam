"""D 批：scripts/build.py 的題庫檢查（不需要瀏覽器）。

D1 布林值不能當成選項編號：Python 把 true 當成 1，複選答案 [true, 2]、分類格 a: false 原本會通過檢查，
   頁面引擎卻把那兩題當成錯誤丟掉，練習簿少題。
D2 易混淆組的 qs 裡放了陣列或物件時，原本直接印出 Python 的 TypeError；布林值 true 還會被當成第 1 題。
D3 config.passLine、config.pace 超出範圍原本照樣通過，頁面默默改用 80、60。
E  練習簿主頁「匯出題庫」存下的檔案（format: "mock-exam-bank"）：--bank、--extract 都能讀；
   作答紀錄備份、版本太新、壞掉的檔案要給看得懂的說明；config.bankExport 只能是 true、false。
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NEG = ROOT / "tests" / "fixtures" / "negative"
BANKS = ROOT / "tests" / "fixtures" / "banks"


def run(*args):
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "build.py"), *map(str, args)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def bank_file(tmp_path, bank, name="bank.json"):
    p = tmp_path / name
    p.write_text(json.dumps(bank, ensure_ascii=False), encoding="utf-8")
    return p


def base(**cfg):
    return {"config": dict({"id": "qa-mock-check", "title": "QA 檢查"}, **cfg),
            "questions": [{"n": i, "q": f"Q{i}", "o": ["yes", "no"], "a": 0, "e": "because"} for i in (1, 2, 3)]}


def assert_rejected(code, out, *must):
    assert code != 0, out
    assert "Traceback" not in out, "不能直接印出 Python 的錯誤訊息：\n" + out
    assert "格式檢查通過" not in out, out
    for m in must:
        assert m in out, f"輸出裡要有「{m}」：\n{out}"


# ---------- D1 ----------

def test_bool_index_fixture_rejected(tmp_path):
    code, out = run("--bank", NEG / "bool-index.json", "--check")
    assert_rejected(code, out, "第 2 題", "複選題的答案 a", "第 3 題", "groups 第 1 組")
    # 預設建置也要失敗，而且不產生新的 HTML
    target = tmp_path / "out.html"
    code, out = run("--bank", NEG / "bool-index.json", "--out", target)
    assert_rejected(code, out)
    assert not target.exists()


@pytest.mark.parametrize("field,value,must", [
    ("mcq_a", True, "單選題的答案 a"),
    ("multi_a", [0, False], "複選題的答案 a"),
    ("cls_a", True, "groups 第 1 組"),
])
def test_booleans_are_not_indexes(tmp_path, field, value, must):
    b = base()
    q = b["questions"][1]
    if field == "mcq_a":
        q["a"] = value
    elif field == "multi_a":
        q.update(type="multi", a=value)
    else:
        q.clear()
        q.update(n=2, type="cls", q="place", items=["p", "q"], groups=[{"t": "x", "s": [{"a": value}, {"a": 1}]}], e="ok")
    code, out = run("--bank", bank_file(tmp_path, b), "--check")
    assert_rejected(code, out, "第 2 題", must)


def test_integer_zero_and_one_still_valid(tmp_path):
    b = base()
    b["questions"][1].update(type="multi", o=["yes", "no", "maybe"], a=[0, 1])
    b["questions"][2] = {"n": 3, "type": "cls", "q": "place", "items": ["p", "q"], "groups": [{"t": "x", "s": [{"a": 0}, {"a": 1}]}], "e": "ok"}
    code, out = run("--bank", bank_file(tmp_path, b), "--check")
    assert code == 0 and "格式檢查通過" in out, out


# ---------- D2 ----------

def test_nested_group_fixture_reports_without_traceback():
    code, out = run("--bank", NEG / "nested-group.json", "--check")
    assert_rejected(code, out, "易混淆組第 1 組", "qs 第 1 個", "陣列")
    assert code == 1


@pytest.mark.parametrize("qs,must", [
    ([{"n": 1}, 2], "物件"),
    ([True, 2], "true"),
    ([None, 1, 2], "null"),
    ([1.5, 1, 2], "整數"),
    (["1", 2], "文字"),
    ([1, 1, 2], "題號 1 重複了"),
    ([1, 99], "99"),
])
def test_group_entries_checked_one_by_one(tmp_path, qs, must):
    b = base()
    b["groups"] = [{"name": "g", "qs": qs}]
    code, out = run("--bank", bank_file(tmp_path, b), "--check")
    assert_rejected(code, out, "易混淆組第 1 組", must)


def test_valid_group_still_passes(tmp_path):
    b = base()
    b["groups"] = [{"name": "g", "qs": [1, 2, 3]}]
    code, out = run("--bank", bank_file(tmp_path, b), "--check")
    assert code == 0, out


# ---------- D3 ----------

def test_bad_config_fixture_rejected():
    code, out = run("--bank", NEG / "bad-config.json", "--check")
    assert_rejected(code, out, "config.passLine", "101", "config.pace", "1")


@pytest.mark.parametrize("cfg,must", [
    ({"passLine": 0}, "config.passLine"),
    ({"passLine": 101}, "config.passLine"),
    ({"passLine": 79.5}, "config.passLine"),
    ({"passLine": "80"}, "config.passLine"),
    ({"passLine": True}, "config.passLine"),
    ({"pace": 9}, "config.pace"),
    ({"pace": 601}, "config.pace"),
    ({"pace": 10.5}, "config.pace"),
    ({"pace": "60"}, "config.pace"),
])
def test_config_out_of_range_rejected(tmp_path, cfg, must):
    code, out = run("--bank", bank_file(tmp_path, base(**cfg)), "--check")
    assert_rejected(code, out, must)


@pytest.mark.parametrize("cfg", [{}, {"passLine": 1}, {"passLine": 100}, {"pace": 10}, {"pace": 600}, {"passLine": 65, "pace": 144}])
def test_config_boundaries_and_defaults_pass(tmp_path, cfg):
    code, out = run("--bank", bank_file(tmp_path, base(**cfg)), "--check")
    assert code == 0, out


# ---------- 既有題庫照樣通過 ----------

@pytest.mark.parametrize("name", sorted(p.stem for p in BANKS.glob("*.json")))
def test_fixture_banks_pass(name):
    code, out = run("--bank", BANKS / f"{name}.json", "--check")
    assert code == 0, out


def test_example_bank_passes():
    code, out = run("--bank", ROOT / "assets" / "example-bank.json", "--images", ROOT / "assets" / "example-images", "--check")
    assert code == 0, out


# ---------- E：匯出的題庫檔 ----------

def export_of(bank, images=None, **extra):
    return dict({"format": "mock-exam-bank", "formatVersion": 1, "engine": "2026-12-20", "id": bank["config"]["id"],
                 "title": bank["config"]["title"], "exportedAt": "2026-12-20T01:02:03.000Z", "bank": bank, "images": images or {}}, **extra)


@pytest.mark.parametrize("cfg,ok", [({"bankExport": False}, True), ({"bankExport": True}, True),
                                    ({"bankExport": "false"}, False), ({"bankExport": 0}, False), ({"bankExport": None}, False)])
def test_bank_export_must_be_boolean(tmp_path, cfg, ok):
    code, out = run("--bank", bank_file(tmp_path, base(**cfg)), "--check")
    if ok:
        assert code == 0, out
    else:
        assert_rejected(code, out, "config.bankExport")


def test_export_file_builds_like_the_bank(tmp_path):
    img = "data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iMTAiLz4="
    b = base()
    b["questions"][0]["img"] = ["p1"]
    exp = bank_file(tmp_path, export_of(b, {"p1": img, "unused": img}), "exp.json")
    out_html = tmp_path / "wb.html"
    code, out = run("--bank", exp, "--out", out_html)
    assert code == 0, out
    assert "讀入練習簿匯出的題庫檔（引擎版本 2026-12-20，2026-12-20T01:02:03.000Z 匯出）" in out
    assert "匯出的題庫檔裡有 1 張圖沒有被題目用到" in out
    html = out_html.read_text(encoding="utf-8")
    assert '"p1": "' + img in html and '"unused"' not in html
    assert '"format": "mock-exam-bank"' not in html, "包裝不能塞進資料區塊"


def test_images_json_overrides_export_images(tmp_path):
    old, new = "data:image/svg+xml;base64,b2xk", "data:image/svg+xml;base64,bmV3"
    b = base()
    b["questions"][0]["img"] = ["p1"]
    exp = bank_file(tmp_path, export_of(b, {"p1": old}), "exp.json")
    imgs = bank_file(tmp_path, {"p1": new}, "images.json")
    out_html = tmp_path / "wb.html"
    code, out = run("--bank", exp, "--images-json", imgs, "--out", out_html)
    assert code == 0, out
    html = out_html.read_text(encoding="utf-8")
    assert new in html and old not in html


def test_extract_export_writes_bank_images_and_extras(tmp_path):
    b = base()
    extras = [{"k": 1, "q": "mine", "o": ["a", "b"], "a": 0, "e": "x", "t": 1}]
    groups = [{"id": 1, "name": "g", "qs": [1, 10001], "t": 2}]
    exp = bank_file(tmp_path, export_of(b, {"p1": "images/p1.png"}, extras=extras, extraGroups=groups), "exp.json")
    code, out = run("--extract", exp, "--dump", tmp_path / "d")
    assert code == 0, out
    assert "已從匯出的題庫檔（引擎版本 2026-12-20，2026-12-20T01:02:03.000Z 匯出）取出 3 題" in out, out
    assert "補充題 1 題、自訂題組 1 組" in out
    assert json.loads((tmp_path / "d" / "bank.json").read_text(encoding="utf-8")) == b
    assert json.loads((tmp_path / "d" / "images.json").read_text(encoding="utf-8")) == {"p1": "images/p1.png"}
    assert json.loads((tmp_path / "d" / "extras.json").read_text(encoding="utf-8")) == {"extras": extras, "extraGroups": groups}
    # 直接拿去產生練習簿也行，但補充題不放進練習簿，要提醒
    code, out = run("--bank", exp, "--out", tmp_path / "wb.html")
    assert code == 0 and "補充題 1 題、自訂題組 1 組（extras、extraGroups），沒有放進練習簿" in out, out


def test_extract_export_without_extras_writes_no_extras_file(tmp_path):
    exp = bank_file(tmp_path, export_of(base()), "exp.json")
    code, out = run("--extract", exp, "--dump", tmp_path / "d")
    assert code == 0, out
    assert not (tmp_path / "d" / "extras.json").exists()
    assert "補充題" not in out


@pytest.mark.parametrize("obj,must", [
    ({"format": "mock-exam-progress", "formatVersion": 1, "state": {}}, "作答紀錄"),
    (dict(export_of(base()), formatVersion=2), "比較新版"),
    (dict(export_of(base()), formatVersion="1"), "formatVersion"),
    (dict(export_of(base()), bank=[1, 2]), "bank 要是"),
    (dict(export_of(base()), images=[]), "images 要是"),
])
@pytest.mark.parametrize("mode", ["--bank", "--extract"])
def test_bad_export_files_explained(tmp_path, obj, must, mode):
    f = bank_file(tmp_path, obj, "f.json")
    args = ("--bank", f, "--check") if mode == "--bank" else ("--extract", f, "--dump", tmp_path / "d")
    code, out = run(*args)
    assert_rejected(code, out, must)
    assert not (tmp_path / "d").exists(), "看不懂的檔案不能留下半套的輸出"


def test_extract_plain_bank_points_to_bank_option(tmp_path):
    code, out = run("--extract", bank_file(tmp_path, base()), "--dump", tmp_path / "d")
    assert_rejected(code, out, "已經是題庫 JSON", "--bank")
    code, out = run("--extract", bank_file(tmp_path, {"hello": 1}, "x.json"), "--dump", tmp_path / "d")
    assert_rejected(code, out, "mock-exam-bank")
    bad = tmp_path / "broken.json"
    bad.write_text('{"format": "mock-exam-bank",', encoding="utf-8")
    code, out = run("--extract", bad, "--dump", tmp_path / "d")
    assert_rejected(code, out, "不是合法的 JSON")
