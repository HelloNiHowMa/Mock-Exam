"""D 批：建置檢查（scripts/build.py）和頁面引擎（loadBank）讀同一份題庫，結果要一致。

只比錯誤訊息不夠，這裡比實際採用的內容：
1. build.py 檢查通過的題庫，頁面不能有錯誤，而且要採用每一題、每一個易混淆組，答案和設定值都和題庫寫的一樣。
2. 頁面丟掉的題目、易混淆組，或改用預設值的設定，build.py 都要當成錯誤，並且指出同一題、同一組、同一個欄位。
3. 頁面改用預設值的設定，畫面上至少要有提醒（手動貼進 HTML、沒經過 build.py 的情形）。
build.py 比頁面嚴格是允許的（例如 1.0 這種寫法，頁面當成 1、build.py 要求整數）。
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import FIX, ROOT, TEMPLATE

BUILD = ROOT / "scripts" / "build.py"
# 頁面會改用預設值的設定：(欄位, 預設值)。bankExport 寫錯時頁面當成 true（引擎版本 2026-12-20 起）。
CFG_DEFAULTS = (("passLine", 80), ("pace", 60), ("bankExport", True))


def three(**cfg):
    return {"config": dict({"id": "qa-parity", "title": "QA parity"}, **cfg),
            "questions": [{"n": i, "q": f"Q{i}", "o": ["yes", "no", "maybe"], "a": 0, "e": "because"} for i in (1, 2, 3)]}


def with_q(bank, n, **fields):
    q = bank["questions"][n - 1]
    q.update(fields)
    return bank


def with_groups(bank, *groups):
    bank["groups"] = [{"name": f"g{i}", "qs": qs} for i, qs in enumerate(groups, 1)]
    return bank


CRAFTED = {
    "mcq-a-true": with_q(three(), 2, a=True),
    "mcq-a-float": with_q(three(), 2, a=1.5),
    "multi-a-bool": with_q(three(), 2, type="multi", a=[True, 2]),
    "multi-a-zero-one": with_q(three(), 2, type="multi", a=[0, 1]),
    "cls-a-false": with_q(three(), 3, type="cls", items=["p", "q"], groups=[{"t": "x", "s": [{"a": False}, {"a": 1}]}]),
    "group-bool": with_groups(three(), [True, 2]),
    "group-object": with_groups(three(), [{"n": 1}, 2, 3]),
    "group-null": with_groups(three(), [None, 1, 2]),
    "group-dup": with_groups(three(), [1, 1, 2]),
    "group-dup-only": with_groups(three(), [1, 1]),
    "group-missing": with_groups(three(), [1, 99]),
    "group-ok": with_groups(three(), [1, 2, 3]),
    "passline-0": three(passLine=0),
    "passline-0.4": three(passLine=0.4),
    "passline-79.5": three(passLine=79.5),
    "passline-string": three(passLine="80"),
    "passline-100": three(passLine=100),
    "pace-9": three(pace=9),
    "pace-10.5": three(pace=10.5),
    "pace-600": three(pace=600),
    "bankexport-false": three(bankExport=False),
    "bankexport-true": three(bankExport=True),
    "bankexport-string": three(bankExport="no"),
    "bankexport-zero": three(bankExport=0),
}


def corpus():
    items = [(f"banks/{p.stem}", json.loads(p.read_text(encoding="utf-8"))) for p in sorted((FIX / "banks").glob("*.json"))]
    items += [(f"negative/{p.stem}", json.loads(p.read_text(encoding="utf-8"))) for p in sorted((FIX / "negative").glob("*.json"))]
    items += [(f"crafted/{k}", v) for k, v in CRAFTED.items()]
    items.append(("example", json.loads((ROOT / "assets" / "example-bank.json").read_text(encoding="utf-8"))))
    return items


def py_check(path, images=None):
    args = [sys.executable, str(BUILD), "--bank", str(path), "--check"] + (["--images", str(images)] if images else [])
    r = subprocess.run(args, capture_output=True, text=True)
    out = r.stdout + r.stderr
    assert "Traceback" not in out, out
    return r.returncode == 0, [l[3:] for l in out.splitlines() if l.startswith("錯誤：")]


def js_load(ctx, path, out, images=None):
    args = [sys.executable, str(BUILD), "--bank", str(path), "--template", str(TEMPLATE), "--out", str(out), "--force"] + (["--images", str(images)] if images else [])
    r = subprocess.run(args, capture_output=True, text=True)
    assert out.exists(), r.stdout + r.stderr
    page = ctx.new_page()
    page.goto(out.as_uri())
    page.wait_for_selector("h1")
    res = page.evaluate("""() => ({
      errors: BANK_LOAD.errors, notes: BANK_LOAD.notes,
      config: {passLine: BANK_LOAD.config.passLine, pace: BANK_LOAD.config.pace, bankExport: BANK_LOAD.config.bankExport},
      qs: BANK_LOAD.questions.map(q => ({n: q.n, a: q.a === undefined ? null : q.a,
            slots: Array.isArray(q.groups) ? q.groups.map(g => g.s.map(x => x.a)) : null})),
      groups: BANK_LOAD.groups.map(g => ({name: g.name, qs: g.qs}))
    })""")
    page.close()
    return res


@pytest.mark.parametrize("name,bank", corpus(), ids=[k for k, _ in corpus()])
def test_build_and_page_agree(ctx, tmp_path, name, bank):
    path = tmp_path / "bank.json"
    path.write_text(json.dumps(bank, ensure_ascii=False), encoding="utf-8")
    images = ROOT / "assets" / "example-images" if name == "example" else None
    py_ok, py_errors = py_check(path, images)
    js = js_load(ctx, path, tmp_path / "wb.html", images)
    py_text = "\n".join(py_errors)

    raw_qs = [q for q in bank.get("questions", []) if isinstance(q, dict)]
    raw_ns = [q.get("n") for q in raw_qs]
    js_ns = [q["n"] for q in js["qs"]]
    dropped = [n for n in raw_ns if n not in js_ns]
    raw_groups = bank.get("groups", [])
    cfg = bank.get("config", {})
    cfg_changed = [k for k, d in CFG_DEFAULTS if k in cfg and js["config"][k] != cfg[k]]

    if py_ok:
        assert js["errors"] == [], f"build.py 通過，頁面卻有錯誤：{js['errors']}"
        assert js_ns == raw_ns, f"build.py 通過，頁面卻少了第 {dropped} 題"
        for q, raw in zip(js["qs"], raw_qs):
            if "a" in raw:
                want = sorted(raw["a"]) if isinstance(raw["a"], list) else raw["a"]   # 頁面把複選答案排序，意思相同
                assert q["a"] == want, f"第 {raw['n']} 題的答案：頁面 {q['a']!r}，題庫 {raw['a']!r}"
            if raw.get("type") == "cls":
                assert q["slots"] == [[x["a"] for x in g["s"]] for g in raw["groups"]]
        assert [g["qs"] for g in js["groups"]] == [g["qs"] for g in raw_groups], "易混淆組的題號要原封不動"
        assert not cfg_changed, f"build.py 通過，頁面卻改用預設值：{cfg_changed}"
        for k, d in CFG_DEFAULTS:
            assert js["config"][k] == cfg.get(k, d)
    else:
        assert py_errors, "build.py 失敗時要列出錯誤"

    # 頁面丟掉或改掉的東西，build.py 都要擋，而且指出同一個地方
    for n in dropped:
        assert not py_ok and re.search(rf"第 {n} 題", py_text), f"頁面丟掉第 {n} 題，build.py 要報錯：{py_text}"
    for i, g in enumerate(raw_groups, 1):
        js_g = next((x for x in js["groups"] if x["name"] == g.get("name")), None)
        if js_g is None or js_g["qs"] != g.get("qs"):
            assert not py_ok and f"易混淆組第 {i} 組" in py_text, f"頁面沒有照原樣採用易混淆組第 {i} 組，build.py 要報錯：{py_text}"
    for k in cfg_changed:
        assert not py_ok and f"config.{k}" in py_text, f"頁面把 config.{k} 改成預設值，build.py 要報錯：{py_text}"
        assert any(f"config.{k}" in x for x in js["notes"] + js["errors"]), f"頁面改用 config.{k} 的預設值時要提醒：{js['notes']}"
