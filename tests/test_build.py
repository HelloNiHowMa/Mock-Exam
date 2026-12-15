"""D 批：scripts/build.py 的題庫檢查（不需要瀏覽器）。

D1 布林值不能當成選項編號：Python 把 true 當成 1，複選答案 [true, 2]、分類格 a: false 原本會通過檢查，
   頁面引擎卻把那兩題當成錯誤丟掉，練習簿少題。
D2 易混淆組的 qs 裡放了陣列或物件時，原本直接印出 Python 的 TypeError；布林值 true 還會被當成第 1 題。
D3 config.passLine、config.pace 超出範圍原本照樣通過，頁面默默改用 80、60。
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
