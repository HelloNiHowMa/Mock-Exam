#!/usr/bin/env python3
"""把題庫 JSON（和圖片）塞進練習簿範本，產生一個可以直接開啟的 HTML。

用法：
  python build.py --bank bank.json --out 練習簿.html [--images 圖片資料夾]
  python build.py --bank bank.json --check          # 只檢查格式與品質，不產生檔案
  python build.py --extract 舊練習簿.html --dump 資料夾 # 從現有練習簿取出 bank.json 和 images.json
  python build.py --bank 資料夾/bank.json --images-json 資料夾/images.json --out 新版.html
  python build.py --extract 匯出的題庫.json --dump 資料夾  # 練習簿主頁「匯出題庫」存下的檔案，也拆成 bank.json、images.json
  python build.py --bank 匯出的題庫.json --out 新版.html    # 或直接拿它產生練習簿（圖片跟著檔案走）

匯出的題庫檔（format: "mock-exam-bank"，引擎版本 2026-12-20 起）：read_bank_file 拆開包裝，格式見 references/schema.md 第 11 節。

情境題組（cases）：題庫可以加一段共用的情境文字底下掛好幾題，檢查規則見 validate_cases 和 references/schema.md 第 5 節。
卷別（sets）、題幹區塊（blk）、逐選項解析（oe）：檢查規則見 validate_sets、blk_error 和 references/schema.md 第 2.7 到 2.9 節、第 7 節。
填空題（type: "fill"）：欄位檢查在 validate，提醒在 fill_notes；比對規則（fill_base、fill_norm）和頁面引擎的 fillBase、fillNorm 一致，見 references/schema.md 2.10。

檢查分兩級：
  錯誤：格式不符，頁面會把那一題排除。有錯誤時預設不產生檔案（加 --force 仍然產生）。
  提醒：格式沒問題，但可能影響出題品質（例如正確答案老是放在同一個位置）。
"""
import argparse, base64, io, json, mimetypes, re, sys, unicodedata
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_TEMPLATE = HERE.parent / "assets" / "template.html"
TYPES = ("mcq", "multi", "cls", "order", "match", "fill")
TYPE_ZH = {"mcq": "單選", "multi": "複選", "cls": "分類", "order": "排序", "match": "配對", "fill": "填空"}
FILL_CMP = ("exact", "nocase")   # 填空題分不分大小寫：exact 要相同，nocase 不分（預設）
FILL_LONG = 40                   # 填空題的答案超過這個字數就提醒


def fill_base(x):
    """和頁面引擎的 fillBase 一致：全形轉半形（NFKC）、連續空白併成一個、去掉頭尾空白、逗號前後的空白拿掉。"""
    return re.sub(r" ?, ?", ",", re.sub(r"\s+", " ", unicodedata.normalize("NFKC", x)).strip())


def fill_norm(x, cmp):
    """照這題的比對方式整理：exact 保留大小寫，nocase 轉小寫。符號、字尾的 s 一律保留。"""
    b = fill_base(x)
    return b if cmp == "exact" else b.lower()


def fill_loose(x):
    """只用來提醒：拿掉符號、空白、大小寫和字尾的 s 之後的樣子（頁面不會這樣比）。"""
    return "".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in re.findall(r"[^\W_]+", fill_base(x).lower()))


def s(x):
    return isinstance(x, str) and x.strip() != ""


def is_int(v):
    """整數，不含 true、false。Python 的 bool 是 int 的子類別（True == 1），頁面引擎的 Number.isInteger(true) 是 false，
    所以照位置或題號用的數字都要用這個判斷，不然 build.py 會放過頁面丟掉的題目。"""
    return isinstance(v, int) and not isinstance(v, bool)


def kind_of(v):
    """錯誤訊息裡說明這個值是什麼。"""
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        return "null（空值）"
    if isinstance(v, list):
        return "陣列"
    if isinstance(v, dict):
        return "物件"
    if isinstance(v, float):
        return f"小數 {v}，不是整數"
    if isinstance(v, str):
        return f"文字「{v}」（不要加引號）"
    return type(v).__name__


def dup(arr):
    seen = set()
    for v in arr:
        k = str(v).strip().lower()
        if k in seen:
            return v
        seen.add(k)
    return None


def void_fields(r):
    """不可作答的兩個欄位：回傳 (錯誤訊息或 None, 是否缺 voidNote)。和頁面引擎的檢查一致。"""
    if "void" in r and not isinstance(r["void"], bool):
        return "void 要是 true 或 false（不加引號）。", False
    if "voidNote" in r and not isinstance(r["voidNote"], str):
        return "voidNote 要是文字。", False
    return None, r.get("void") is True and not s(r.get("voidNote"))


VOID_NO_NOTE = "標成不可作答（void），但沒有用 voidNote 說明這題哪裡有問題。"

# 舊版練習簿用 const FIGS 放 HTML 圖表，題目文字裡寫 [[fig:代號]]。新版引擎不認得，會原樣顯示。
FIG_MARK = "[[fig:"
FIG_RE = re.compile(r"\[\[fig:([^\]\s]+)\]\]")
FIG_FIELDS = (("q", "題目"), ("o", "選項"), ("items", "項目"), ("pairs", "配對"), ("e", "解析"))


def fig_fields(q):
    """題目裡哪些欄位有 [[fig:…]]，回傳欄位的中文名稱。"""
    out = []
    for f, zh in FIG_FIELDS:
        v = q.get(f)
        if v is not None and FIG_MARK in (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)):
            out.append(zh)
    return out


def px_width(src):
    """data URI 圖片的像素寬度；SVG 用 width 屬性（沒有時用 viewBox 的寬）。讀不出來（路徑、網址、格式不認得）時回傳 None。"""
    m = re.match(r"data:([^;,]+)(;base64)?,(.*)$", src or "", re.S)
    if not m:
        return None
    try:
        raw = base64.b64decode(m.group(3)) if m.group(2) else m.group(3).encode()
    except Exception:
        return None
    mime = m.group(1).lower()
    try:
        if mime == "image/svg+xml":
            from urllib.parse import unquote
            head = re.search(r"<svg\b[^>]*>", raw.decode("utf-8", "replace") if m.group(2) else unquote(raw.decode()), re.S)
            if not head:
                return None
            w = re.search(r'\swidth\s*=\s*["\']\s*([\d.]+)\s*(px)?\s*["\']', head.group(0))
            if w:
                return round(float(w.group(1)))
            vb = re.search(r'\sviewBox\s*=\s*["\']\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)', head.group(0))
            return round(float(vb.group(1))) if vb else None
        if raw[:8] == b"\x89PNG\r\n\x1a\n":
            return int.from_bytes(raw[16:20], "big")
        if raw[:4] == b"GIF8":
            return int.from_bytes(raw[6:8], "little")
        if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
            kind = raw[12:16]
            if kind == b"VP8 ":
                return int.from_bytes(raw[26:28], "little") & 0x3FFF
            if kind == b"VP8L":
                return 1 + (((raw[22] & 0x3F) << 8) | raw[21])
            if kind == b"VP8X":
                return 1 + int.from_bytes(raw[24:27], "little")
            return None
        if raw[:2] == b"\xff\xd8":
            i = 2
            while i + 9 < len(raw):
                if raw[i] != 0xFF:
                    i += 1; continue
                mk = raw[i + 1]
                if mk in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    return int.from_bytes(raw[i + 7:i + 9], "big")
                if mk in (0xD8, 0x01) or 0xD0 <= mk <= 0xD7 or mk == 0xFF:
                    i += 2 if mk != 0xFF else 1; continue
                i += 2 + int.from_bytes(raw[i + 2:i + 4], "big")
    except Exception:
        return None
    return None


def oimg_width_notes(bank, imgs):
    """同一題的選項圖片寬度不一樣時提醒：頁面依像素寬度縮放，寬度不同字級就不一致。"""
    out = []
    for q in bank.get("questions", []) if isinstance(bank, dict) else []:
        if not (isinstance(q, dict) and isinstance(q.get("oimg"), list)):
            continue
        ids = []
        for x in q["oimg"]:
            if isinstance(x, str) and x in imgs and x not in ids:
                ids.append(x)
        ws = [(x, px_width(imgs[x])) for x in ids]
        ws = [(x, w) for x, w in ws if w]
        if len({w for _, w in ws}) > 1:
            where = f"第 {q['n']} 題" if isinstance(q.get("n"), int) else "有一題"
            out.append(f"{where}：選項圖片的寬度不一樣（{'、'.join(f'{x} {w}px' for x, w in ws)}）。頁面依圖片的像素寬度縮放，寬度不同，圖裡的字看起來就大小不一。"
                       "請用同一個畫布寬度輸出這一題的選項圖片（內容靠左、右邊留白）。")
    return out


def ch_key(v):
    """章節 id／題目的 ch 轉成比對用的文字：0 以上的整數，或 1 到 20 個字的文字。和頁面引擎的 chKey 一致。"""
    if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
        return str(v)
    if isinstance(v, str) and v.strip() and len(v.strip()) <= 20:
        return v.strip()
    return None


def validate_chapters(bank, errors):
    """檢查 chapters，回傳 [(key, name, exam)]，依原本的順序。"""
    cs = bank.get("chapters", [])
    if not isinstance(cs, list):
        errors.append("chapters 要是陣列。")
        return []
    out, seen = [], set()
    for i, c in enumerate(cs, 1):
        where = f"章節第 {i} 筆" + (f"（{c['name'].strip()}）" if isinstance(c, dict) and s(c.get("name")) else "")
        if not isinstance(c, dict):
            errors.append(f'{where}：要是一個 {{ }} 物件，例如 {{"id": 1, "name": "第 1 章 測試基礎"}}。'); continue
        k = ch_key(c.get("id"))
        if k is None:
            errors.append(f"{where}：id 要是 0 以上的整數或 1 到 20 個字的文字，題目的 ch 用它對到這一章。"); continue
        if k in seen:
            errors.append(f"{where}：id「{k}」重複了。"); continue
        if not s(c.get("name")):
            errors.append(f"{where}：缺少章節名稱 name。"); continue
        if "sub" in c and not isinstance(c["sub"], str):
            errors.append(f"{where}：sub 要是文字。"); continue
        ex = c.get("exam", 0)
        if not (isinstance(ex, int) and not isinstance(ex, bool) and ex >= 0):
            errors.append(f"{where}：exam（正式考試這一章的題數）要是 0 以上的整數。"); continue
        seen.add(k)
        out.append((k, c["name"].strip(), ex))
    return out


def ch_error(r, keys):
    """題目或縮寫題的 ch 有問題時回傳錯誤訊息。"""
    if "ch" not in r:
        return None
    k = ch_key(r["ch"])
    if k is None or k not in keys:
        return f"章節 ch「{r['ch']}」對不到 chapters 裡的任何一章" + ("（題庫沒有 chapters）" if not keys else "") + "。"
    return None


def validate_sets(bank, errors):
    """檢查 sets（卷別），回傳 {key: name}，依原本的順序。id 的規則和章節相同。"""
    cs = bank.get("sets", [])
    if not isinstance(cs, list):
        errors.append("sets 要是陣列。")
        return {}
    out = {}
    for i, c in enumerate(cs, 1):
        where = f"卷別第 {i} 筆" + (f"（{c['name'].strip()}）" if isinstance(c, dict) and s(c.get("name")) else "")
        if not isinstance(c, dict):
            errors.append(f'{where}：要是一個 {{ }} 物件，例如 {{"id": "A", "name": "A 卷"}}。'); continue
        k = ch_key(c.get("id"))
        if k is None:
            errors.append(f"{where}：id 要是 0 以上的整數或 1 到 20 個字的文字，題目的 set 用它對到這一卷。"); continue
        if k in out:
            errors.append(f"{where}：id「{k}」重複了。"); continue
        if not s(c.get("name")):
            errors.append(f'{where}：缺少卷別名稱 name，例如 "A 卷"。'); continue
        out[k] = c["name"].strip()
    return out


def validate_config(cfg, errors):
    """config 裡卷別、整套模擬考和成績頁的選用設定。頁面遇到格式不對時只提醒、改用預設值，這裡當成錯誤。"""
    # 及格線、每題秒數：要是範圍內的整數；沒寫才用預設值（80、60）。頁面遇到超界、小數或文字時提醒並改用預設或四捨五入。
    for k, lo, hi, what, eg in (("passLine", 1, 100, "及格線，%", 80), ("pace", 10, 600, "模擬考倒計時每題秒數", 60)):
        if k in cfg and not (is_int(cfg[k]) and lo <= cfg[k] <= hi):
            errors.append(f"config.{k}（{what}）要是 {lo} 到 {hi} 的整數（不加引號），例如 {eg}；目前是 {json.dumps(cfg[k], ensure_ascii=False)}。")
    sl = cfg.get("setLabels")
    if sl is not None:
        if not isinstance(sl, dict):
            errors.append('config.setLabels 要是 { } 物件，例如 {"set": "官方範例題", "add": "官方附加題", "unoff": "原創練習題"}。')
        else:
            for k, v in sl.items():
                if k not in ("set", "add", "unoff"):
                    errors.append(f"config.setLabels 裡的「{k}」不認得，只能是 set、add、unoff。")
                elif not s(v):
                    errors.append(f"config.setLabels.{k} 要是文字。")
    fm = cfg.get("fullMinutes")
    if fm is not None and not (isinstance(fm, (int, float)) and not isinstance(fm, bool) and 0 < fm <= 1440):
        errors.append("config.fullMinutes（整套模擬考的時間，分鐘）要是大於 0 的數字，例如 60。")
    xt = cfg.get("extraTime")
    if xt is not None and not (isinstance(xt, (int, float)) and not isinstance(xt, bool) and 0 < xt <= 1):
        errors.append("config.extraTime（非母語加時的比例）要是大於 0、最多 1 的數字，例如 0.25 代表多 25%。")
    for k in ("multiCount", "passCount", "bankExport"):
        if k in cfg and not isinstance(cfg[k], bool):
            errors.append(f"config.{k} 要是 true 或 false（不加引號）。")
    if "fillCmp" in cfg and cfg["fillCmp"] not in FILL_CMP:
        errors.append('config.fillCmp（填空題預設分不分大小寫）要是 "exact"（大小寫要相同）或 "nocase"（不分大小寫）。')
    for k in ("fullNote", "notice", "printNotice", "printNoticeUnoff"):
        if k in cfg and not isinstance(cfg[k], str):
            errors.append(f"config.{k} 要是文字。")


BLK_TYPES = ("table", "box", "pre", "img", "svg")
MARK_RE = re.compile(r"\{\{(\d+)\}\}")


def svg_bad(v):
    """SVG 裡不能有的東西：script、on* 屬性、javascript: 連結。和頁面引擎的檢查一致。"""
    if re.search(r"<script\b", v, re.I):
        return "script"
    if re.search(r"<[^>]*\son[a-z]+\s*=", v, re.I):
        return "on* 屬性（例如 onclick）"
    if re.search(r"javascript\s*:", v, re.I):
        return "javascript: 連結"
    return ""


def blk_error(q, image_keys, notes, where):
    """題幹區塊 blk 的檢查，回傳錯誤訊息或 None；不影響格式的事寫進 notes。和頁面引擎的檢查一致，只有圖片找不到時這裡是錯誤。"""
    b = q["blk"]
    if not (isinstance(b, list) and b):
        return "blk（題幹區塊）要是至少一個區塊的陣列，題目文字 q 用 {{0}}、{{1}} 標出位置。"
    for i, x in enumerate(b):
        at = f"blk 第 {i + 1} 個區塊（{{{{{i}}}}}）"
        if not (isinstance(x, dict) and x.get("t") in BLK_TYPES):
            return f"{at}要有類型 t：table、box、pre、img 或 svg。"
        t = x["t"]
        if t == "table":
            rows = x.get("rows")
            if not (isinstance(rows, list) and rows and all(isinstance(r, list) and r and all(isinstance(c, str) for c in r) for r in rows)):
                return f'{at}：表格的 rows 要是每列都是文字陣列的陣列，例如 [["", "第 1 次"], ["TC1", "通過"]]。'
            w = len(rows[0])
            for ri, r in enumerate(rows, 1):
                if len(r) != w:
                    return f"{at}：表格第 {ri} 列有 {len(r)} 格，第 1 列有 {w} 格，每一列的格數要一樣（空白的格子寫 \"\"）。"
            for k, lim, zh in (("hr", len(rows), "表頭有幾列"), ("hc", w, "左邊有幾欄是標題")):
                if k in x and not (isinstance(x[k], int) and not isinstance(x[k], bool) and 0 <= x[k] <= lim):
                    return f"{at}：{k}（{zh}）要是 0 到 {lim} 的整數。"
            if "cap" in x and not isinstance(x["cap"], str):
                return f"{at}：cap（表格標題）要是文字。"
        elif t in ("box", "pre"):
            if not s(x.get("text")):
                return f"{at}：{'方框' if t == 'box' else '程式碼'}區塊要有文字 text。"
        elif t == "img":
            if not s(x.get("img")):
                return f'{at}：圖片區塊要有圖片代號 img，例如 "std1"。'
            if "w" in x and not (isinstance(x["w"], (int, float)) and not isinstance(x["w"], bool) and 0 < x["w"] <= 4000):
                return f"{at}：w（顯示寬度，px）要是大於 0 的數字。"
            if "alt" in x and not isinstance(x["alt"], str):
                return f"{at}：alt（圖片的文字說明）要是文字。"
            if x["img"] not in image_keys:
                return f"{at}：圖片 {x['img']} 找不到（圖片檔名去掉副檔名就是代號）。"
            if not s(x.get("alt")):
                notes.append(f"{where}：{at}沒有 alt。螢幕報讀和 AI 解析看不到圖時，只能靠 alt 知道圖裡有什麼，建議把圖的內容寫成一兩句話。")
        else:
            v = x.get("svg")
            if not (s(v) and re.match(r"\s*<svg[\s>]", v, re.I)):
                return f"{at}：svg 區塊的 svg 要是以 <svg 開頭的 SVG 原始碼。"
            bad = svg_bad(v)
            if bad:
                return f"{at}：svg 裡不能有 {bad}，頁面不會執行 SVG 裡的程式。"
            if "alt" in x and not isinstance(x["alt"], str):
                return f"{at}：alt（圖的文字說明）要是文字。"
            if re.search(r"<style\b", v, re.I):
                notes.append(f"{where}：{at}的 svg 裡有 <style>。內嵌的 SVG 樣式會套用到整個頁面，建議改用屬性（fill、stroke）。")
            if not s(x.get("alt")):
                notes.append(f"{where}：{at}沒有 alt。SVG 不會送給 AI 解析，AI 和螢幕報讀只能靠 alt 知道圖裡有什麼。")
    if not isinstance(q.get("q"), str):
        return "有 blk 時要有題目文字 q，並用 {{0}}、{{1}} 標出區塊的位置。"
    marks = [int(m) for m in MARK_RE.findall(q["q"])]
    over = [m for m in marks if m >= len(b)]
    if over:
        return f"題目文字裡有 {{{{{over[0]}}}}}，但 blk 只有 {len(b)} 個區塊（從 {{{{0}}}} 數起）。"
    for i in range(len(b)):
        c = marks.count(i)
        if c != 1:
            return f"{{{{{i}}}}} 在題目文字裡出現了 {c} 次，每個區塊只能放一次。" if c else f"blk 有 {len(b)} 個區塊，但題目文字裡沒有 {{{{{i}}}}}，這個區塊不會顯示。"
    return None


def flag01(v):
    return v is True or (v == 1 and not isinstance(v, bool) and isinstance(v, int))


def set_error(q, n, sets):
    """卷別 set、卷內題號 no、附加題 add、原創題 unoff、學習目標 lo、認知層級 k、出處 ref 的格式。回傳錯誤訊息或 None。"""
    if "set" in q:
        k = ch_key(q["set"])
        if k is None or k not in sets:
            return f"卷別 set「{q['set']}」對不到 sets 裡的任何一卷" + ("（題庫沒有 sets）" if not sets else "") + "。"
        if n > 999:
            return "只有題庫的題目（1 到 999）能標卷別 set，1001 以上的內建補充題不行。"
    if "no" in q:
        v = q["no"]
        if not ((isinstance(v, str) and v.strip() and len(v.strip()) <= 10) or (isinstance(v, int) and not isinstance(v, bool) and v >= 0)):
            return 'no（卷內題號）要是 1 到 10 個字的文字或整數，例如 "23"。'
    for f in ("add", "unoff"):
        if f in q and not (isinstance(q[f], bool) or (isinstance(q[f], int) and q[f] in (0, 1))):
            return f"{f} 要是 true 或 false（不加引號）。"
    for f in ("lo", "k", "ref"):
        if f in q and not isinstance(q[f], str):
            return f"{f} 要是文字。"
    return None


def validate(bank, image_keys):
    """回傳 (錯誤, 提醒, 不可作答的題數)。不可作答只算格式正確、會出現在頁面上的題目和縮寫題。"""
    errors, notes = [], []
    if not isinstance(bank, dict):
        return ["題庫要是一個 { } 物件。"], notes, 0
    cfg = bank.get("config")
    if not isinstance(cfg, dict):
        errors.append("缺少 config 設定。")
        cfg = {}
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,39}", str(cfg.get("id", ""))):
        errors.append('config.id 要用 2 到 40 個小寫英文、數字或連字號，例如 "fw-upgrade-101"。')
    if not s(cfg.get("title")):
        errors.append("config.title（練習簿標題）不能空白。")
    for k in ("aiRole", "aiBasis", "abbrScope"):
        if not s(cfg.get(k)):
            notes.append(f"config.{k} 沒有填，AI 解析會用通用的說法。")
    validate_config(cfg, errors)

    chapters = validate_chapters(bank, errors)
    ch_keys = {k for k, _, _ in chapters}
    sets = validate_sets(bank, errors)

    qs = bank.get("questions")
    if not isinstance(qs, list):
        errors.append("題庫缺少 questions 陣列。")
        qs = []
    seen, valid = set(), []
    for idx, q in enumerate(qs):
        where = f"第 {q['n']} 題" if isinstance(q, dict) and isinstance(q.get("n"), int) else f"questions 裡的第 {idx + 1} 筆"

        def bad(msg):
            errors.append(f"{where}：{msg}")

        if not isinstance(q, dict):
            bad("要是一個 { } 物件。"); continue
        t = q.get("type", "mcq")
        if t not in TYPES:
            bad(f"type「{t}」不認得，只能是 {'、'.join(TYPES)}（縮寫題放在 abbr）。"); continue
        n = q.get("n")
        if not is_int(n) or not 1 <= n <= 9998 or n == 1000:
            bad("n 要是 1 到 999（題庫）或 1001 到 9998（頁面內建的補充題）的整數。"); continue
        if n in seen:
            bad("n 重複了。"); continue
        if t in ("mcq", "multi", "cls", "fill") and not s(q.get("q")):
            bad("缺少題目文字 q。"); continue
        if "q" in q and not isinstance(q["q"], str):
            bad("q 要是文字。"); continue
        if "e" in q and not isinstance(q["e"], str):
            bad("解析 e 要是文字。"); continue
        if not s(q.get("e")):
            notes.append(f"{where}：沒有解析 e。")
        img_bad = False
        for f in ("img", "eimg"):
            if f in q:
                if not (isinstance(q[f], list) and all(s(x) for x in q[f])):
                    bad(f'{f} 要是圖片代號的陣列，例如 ["topo1"]。'); img_bad = True; break
                miss = [x for x in q[f] if x not in image_keys]
                if miss:
                    errors.append(f"{where}：{f} 用到的圖片 {'、'.join(miss)} 找不到（圖片檔名去掉副檔名就是代號）。")
        if img_bad:
            continue
        # 不可作答只是多一個狀態，題目原本的欄位下面照常檢查
        verr, no_note = void_fields(q)
        if verr:
            bad(verr); continue
        if no_note:
            notes.append(f"{where}：{VOID_NO_NOTE}")
        cerr = ch_error(q, ch_keys)
        if cerr:
            bad(cerr); continue
        serr = set_error(q, n, sets)
        if serr:
            bad(serr); continue
        if "blk" in q:
            berr = blk_error(q, image_keys, notes, where)
            if berr:
                bad(berr); continue
        if "oimg" in q and t not in ("mcq", "multi"):
            bad("oimg（選項圖片）只能用在單選和複選題。"); continue
        if "oe" in q and t not in ("mcq", "multi"):
            bad("oe（逐選項解析）只能用在單選和複選題。"); continue
        if t in ("mcq", "multi"):
            o = q.get("o")
            if not (isinstance(o, list) and 2 <= len(o) <= 6 and all(s(x) for x in o)):
                bad("選項 o 要是 2 到 6 個非空白的文字。"); continue
            d = dup(o)
            if d is not None:
                bad(f"選項「{d}」重複了。"); continue
            if "oimg" in q:
                oi = q["oimg"]
                if not (isinstance(oi, list) and len(oi) == len(o) and all(x is None or s(x) for x in oi)):
                    eg = json.dumps([None if i == 2 else f"tbl{i + 1}" for i in range(len(o))])
                    bad(f"oimg 要是和選項 o 一樣長（{len(o)} 格）的陣列，每格是圖片代號或 null（那個選項沒有圖），例如 {eg}。"); continue
                miss = [x for x in oi if x is not None and x not in image_keys]
                if miss:
                    errors.append(f"{where}：oimg 用到的圖片 {'、'.join(miss)} 找不到（圖片檔名去掉副檔名就是代號）。")
            if "oe" in q:
                oe = q["oe"]
                if not (isinstance(oe, list) and len(oe) == len(o) and all(isinstance(x, str) for x in oe)):
                    bad(f'oe（逐選項解析）要是和選項 o 一樣長（{len(o)} 格）的文字陣列，照 o 的順序寫；某個選項不需要說明時寫 ""。'); continue
                if not any(s(x) for x in oe):
                    notes.append(f"{where}：oe 每一格都是空的，不會顯示逐選項解析。")
            a = q.get("a")
            if t == "mcq":
                if not is_int(a) or not 0 <= a < len(o):
                    bad(f"單選題的答案 a 要是 0 到 {len(o) - 1} 的整數（0 代表第一個選項）。"); continue
            else:
                if not (isinstance(a, list) and a and all(is_int(i) and 0 <= i < len(o) for i in a)):
                    bad(f"複選題的答案 a 要是陣列，例如 [0, 2]，數字介於 0 到 {len(o) - 1}（true、false 不算數字）。"); continue
                if len(set(a)) != len(a):
                    bad("答案 a 裡有重複的數字。"); continue
        elif t == "cls":
            items = q.get("items")
            if not (isinstance(items, list) and len(items) >= 2 and all(s(x) for x in items)):
                bad("分類題的 items 要是至少 2 個非空白的文字。"); continue
            d = dup(items)
            if d is not None:
                bad(f"項目「{d}」重複了。"); continue
            groups = q.get("groups")
            if not (isinstance(groups, list) and groups):
                bad("分類題要有 groups，至少一組。"); continue
            used, ok = set(), True
            for gi, g in enumerate(groups, 1):
                if not (isinstance(g, dict) and isinstance(g.get("t", ""), str) and isinstance(g.get("s"), list) and g["s"]):
                    bad(f'groups 第 {gi} 組要有標題 t 和至少一格 s，例如 {{"t": "控制面", "s": [{{"a": 0}}]}}。'); ok = False; break
                for sl in g["s"]:
                    if not (isinstance(sl, dict) and is_int(sl.get("a")) and 0 <= sl["a"] < len(items)):
                        bad(f"groups 第 {gi} 組有一格的 a 不是 0 到 {len(items) - 1} 的整數（true、false 不算數字）。"); ok = False; break
                    if "l" in sl and not isinstance(sl["l"], str):
                        bad(f"groups 第 {gi} 組有一格的標籤 l 不是文字。"); ok = False; break
                    if sl["a"] in used:
                        bad(f"項目「{items[sl['a']]}」被放進兩個格子。"); ok = False; break
                    used.add(sl["a"])
                if not ok:
                    break
            if not ok:
                continue
            unused = len(items) - len(used)
            if unused and not re.search(r"用不到|不需要|多餘", q["q"]):
                notes.append(f"{where}：有 {unused} 個項目用不到，建議在題目註明「有 {unused} 個項目用不到」。")
        elif t == "order":
            items = q.get("items")
            if not (isinstance(items, list) and len(items) >= 2 and all(s(x) for x in items)):
                bad("排序題的 items 要是至少 2 個非空白的文字，照正確順序寫。"); continue
            d = dup(items)
            if d is not None:
                bad(f"項目「{d}」重複了。"); continue
        elif t == "match":
            pairs = q.get("pairs")
            if not (isinstance(pairs, list) and len(pairs) >= 2 and all(isinstance(p, list) and len(p) == 2 and s(p[0]) and s(p[1]) for p in pairs)):
                bad("配對題的 pairs 要是至少 2 組 [左, 右]，兩邊都要有文字。"); continue
            d = dup([p[0] for p in pairs]) or dup([p[1] for p in pairs])
            if d is not None:
                bad(f"「{d}」重複了，配對會無法判定。"); continue
        elif t == "fill":
            ans = q.get("ans")
            if not (isinstance(ans, str) and ans.strip() and len(ans.strip()) <= 80):
                bad("填空題的 ans（標準答案）要是 1 到 80 個字的文字。"); continue
            if "alts" in q and not (isinstance(q["alts"], list) and all(isinstance(x, str) and len(x.strip()) <= 80 for x in q["alts"])):
                bad("alts（其他也算對的寫法）要是文字陣列，每個最多 80 個字。"); continue
            if "cmp" in q and q["cmp"] not in FILL_CMP:
                bad('cmp 要是 "exact"（大小寫要相同）或 "nocase"（不分大小寫）。'); continue
        seen.add(n)
        valid.append(q)

    if sets:
        notes.extend(set_notes(sets, valid))
    for q in valid:
        if "set" not in q and ("no" in q or flag01(q.get("add"))):
            notes.append(f"第 {q['n']} 題：有 {'no' if 'no' in q else 'add'} 但沒有 set，卷內題號和附加題只在有卷別的題目上才有作用。")

    ab = bank.get("abbr", [])
    if not isinstance(ab, list):
        errors.append("abbr 要是陣列。"); ab = []
    seen_ab, void_ab, valid_ab = set(), [], []
    for i, r in enumerate(ab, 1):
        if isinstance(r, list):
            r = {"cat": r[0] if len(r) > 0 else "", "abbr": r[1] if len(r) > 1 else "", "full": r[2] if len(r) > 2 else "", "alts": r[3] if len(r) > 3 else [], "e": r[4] if len(r) > 4 else ""}
        if not (isinstance(r, dict) and s(r.get("abbr")) and s(r.get("full"))):
            errors.append(f"縮寫題第 {i} 筆：要有縮寫 abbr 和英文全名 full。"); continue
        k = r["abbr"].strip().lower()
        if k in seen_ab:
            errors.append(f"縮寫題第 {i} 筆（{r['abbr']}）：縮寫重複了。"); continue
        if "alts" in r and not (isinstance(r["alts"], list) and all(isinstance(x, str) for x in r["alts"])):
            errors.append(f"縮寫題第 {i} 筆（{r['abbr']}）：alts 要是文字陣列。"); continue
        verr, no_note = void_fields(r)
        if verr:
            errors.append(f"縮寫題第 {i} 筆（{r['abbr']}）：{verr}"); continue
        if no_note:
            notes.append(f"縮寫題第 {i} 筆（{r['abbr']}）：{VOID_NO_NOTE}")
        cerr = ch_error(r, ch_keys)
        if cerr:
            errors.append(f"縮寫題第 {i} 筆（{r['abbr']}）：{cerr}"); continue
        if r.get("void") is True:
            void_ab.append(r["abbr"].strip())
        seen_ab.add(k)
        valid_ab.append(r)

    gs = bank.get("groups", [])
    if not isinstance(gs, list):
        errors.append("groups 要是陣列。"); gs = []
    vn = {q["n"] for q in valid}
    void_n = sorted(q["n"] for q in valid if q.get("void") is True)
    for i, g in enumerate(gs, 1):
        if not (isinstance(g, dict) and s(g.get("name")) and isinstance(g.get("qs"), list)):
            errors.append(f"易混淆組第 {i} 組：要有名稱 name 和題號陣列 qs。"); continue
        where = f"易混淆組第 {i} 組（{g['name'].strip()}）"
        # 逐項檢查型別再比對題號：陣列、物件不能放進 set（原本會印出 TypeError），true 也不能當成第 1 題。
        ok_ns, seen_g = [], set()
        for j, x in enumerate(g["qs"], 1):
            if not is_int(x):
                errors.append(f"{where}：qs 第 {j} 個是{kind_of(x)}，不是題號；qs 要寫題目的 n，例如 [12, 15]。"); continue
            if x in seen_g:
                errors.append(f"{where}：題號 {x} 重複了。"); continue
            seen_g.add(x)
            if x not in vn:
                errors.append(f"{where}：題號 {x} 不存在或有錯。"); continue
            ok_ns.append(x)
        if len(ok_ns) < 2:
            errors.append(f"{where}：至少要有兩題有效的題目。")
        elif len([x for x in ok_ns if x not in void_n]) < 2:
            notes.append(f"{where}：扣掉不可作答的題目後不到兩題，這一組不會出現在練習裡。")
    case_of = validate_cases(bank, valid, valid_ab, image_keys, errors, notes, {k: name for k, name, _ in chapters})
    notes.extend(fill_notes(valid, case_of, cfg.get("fillCmp") if cfg.get("fillCmp") in FILL_CMP else "nocase"))
    if void_n or void_ab:
        which = ([f"第 {'、'.join(map(str, void_n))} 題"] if void_n else []) + ([f"縮寫題 {'、'.join(void_ab)}"] if void_ab else [])
        notes.append(f"有 {len(void_n) + len(void_ab)} 題標成不可作答（{'，'.join(which)}）：這些題目不計入題數，也不會出題；拿掉 void 就會恢復，原本的作答紀錄都還在。")
    if chapters:
        notes.extend(chapter_notes(chapters, [q for q in valid if q.get("void") is not True], [r for r in valid_ab if r.get("void") is not True]))
    for q in valid:
        where = fig_fields(q)
        if where:
            notes.append(f"第 {q['n']} 題：{'、'.join(where)}裡有 [[fig:…]]，這是舊版練習簿放圖表的寫法，新版引擎不會轉換，頁面會原樣顯示這段文字。"
                         "題目文字裡的表格請改寫成題幹區塊 blk 的 table（{{0}}），選項本身是表格時輸出成圖片、改用 oimg（選項圖片）引用，再把文字裡的 [[fig:…]] 換成簡短說明。")
    if not valid and not ab:
        errors.append("題庫裡沒有任何有效的題目。")
    return errors, notes + quality(valid, case_of, cfg.get("multiCount") is True), len(void_n) + len(void_ab)


FIG_WORDS = r"圖上|圖中|附圖|如圖"
CASE_LONG = 800   # 情境文字超過這個字數就提醒：手機上大約要捲三個畫面


def validate_cases(bank, valid, valid_ab, image_keys, errors, notes, ch_names):
    """檢查情境題組（cases），回傳 {題號: {"title", "img", "text", "qs"}}，只含沒有錯誤的題組。
    頁面引擎遇到題組本身的格式錯誤（id、title、text、qs、img）會整組略過；qs 裡個別題號有問題時只提醒、略過那一題。
    build.py 一律當成錯誤，因為頁面上那一題會變成不屬於任何題組，和出題的人想的不一樣。"""
    cs = bank.get("cases", [])
    if not isinstance(cs, list):
        errors.append("cases 要是陣列。")
        return {}
    vq = {q["n"]: q for q in valid}
    ab_names = {r["abbr"].strip().lower() for r in valid_ab}
    seen_ids, owner, out = set(), {}, {}
    for i, c in enumerate(cs, 1):
        where = f"情境題組第 {i} 組" + (f"（{c['title'].strip()}）" if isinstance(c, dict) and s(c.get("title")) else "")
        if not isinstance(c, dict):
            errors.append(f'{where}：要是一個 {{ }} 物件，例如 {{"id": "hsr", "title": "高鐵票務系統", "text": "……", "qs": [312, 313]}}。'); continue
        k = ch_key(c.get("id"))
        if k is None:
            errors.append(f"{where}：id 要是 0 以上的整數或 1 到 20 個字的文字，規則和章節的 id 相同。"); continue
        if k in seen_ids:
            errors.append(f"{where}：id「{k}」重複了。"); continue
        seen_ids.add(k)
        bad = False
        if not s(c.get("title")):
            errors.append(f"{where}：缺少題組名稱 title。"); bad = True
        if not s(c.get("text")):
            errors.append(f"{where}：缺少情境文字 text。"); bad = True
        qs = c.get("qs")
        if not (isinstance(qs, list) and qs):
            errors.append(f"{where}：缺少題號陣列 qs，例如 [312, 313]。"); bad = True; qs = []
        img = c.get("img", [])
        if not (isinstance(img, list) and all(s(x) for x in img)):
            errors.append(f'{where}：img 要是圖片代號的陣列，例如 ["seatmap"]。'); bad = True; img = []
        miss = [x for x in img if x not in image_keys]
        if miss:
            errors.append(f"{where}：img 用到的圖片 {'、'.join(miss)} 找不到（圖片檔名去掉副檔名就是代號）。"); bad = True
        members = []
        for n in qs:
            if isinstance(n, str) and n.strip().lower() in ab_names:
                errors.append(f"{where}：縮寫題「{n.strip()}」不能放進情境題組。"); bad = True; continue
            if not isinstance(n, int) or isinstance(n, bool):
                errors.append(f"{where}：qs 裡的「{n}」不是題號，qs 要寫題目的 n。"); bad = True; continue
            if 20000 < n <= 20000 + len(valid_ab):
                errors.append(f"{where}：{n} 是縮寫題的編號，縮寫題不能放進情境題組。"); bad = True; continue
            if n > 10000:
                errors.append(f"{where}：{n} 是頁面上新增的補充題的編號，不能放進情境題組；只有題庫裡的題目（1 到 9998）可以。"); bad = True; continue
            if n in members:
                errors.append(f"{where}：題號 {n} 重複了。"); bad = True; continue
            if n not in vq:
                errors.append(f"{where}：題號 {n} 不存在或格式有錯。"); bad = True; continue
            if n in owner:
                errors.append(f"{where}：第 {n} 題已經在情境題組「{owner[n]}」裡，一題只能屬於一個情境題組。"); bad = True; continue
            members.append(n)
        if bad or not members:
            continue
        title, text = c["title"].strip(), c["text"].strip()
        for n in members:
            owner[n] = title
            out[n] = {"title": title, "img": img, "text": text, "qs": members}
        live = [n for n in members if vq[n].get("void") is not True]
        if not live:
            notes.append(f"{where}：題目都標成不可作答，這一組不會出現。")
        elif len(members) == 1:
            notes.append(f"{where}：只有一題。情境題組是給同一段情境出好幾題用的，只有一題時把情境寫進題目就好。")
        elif len(live) == 1:
            notes.append(f"{where}：扣掉不可作答的題目後只剩一題。")
        if ch_names and len(live) > 1:
            chs = []
            for n in live:
                v = ch_key(vq[n].get("ch")) if "ch" in vq[n] else None
                if v not in chs:
                    chs.append(v)
            if len(chs) > 1:
                names = "、".join(ch_names.get(v, v) if v is not None else "未標章節" for v in chs)
                notes.append(f"{where}：題目分在 {len(chs)} 個章節（{names}）。依章節出題時只勾其中一章，這一組會被拆開；"
                             "模擬考「照正式考試」時整組算在第一題所在的章節。如果是同一章的內容，請把 ch 改成一樣。")
        if re.search(FIG_WORDS, text) and not img:
            notes.append(f"{where}：情境文字提到圖，但沒有附圖（img）。")
        if len(text) > CASE_LONG:
            notes.append(f"{where}：情境文字有 {len(text)} 字，超過 {CASE_LONG} 字。手機上要捲好幾個畫面才看完，建議刪掉和題目無關的背景，或拆成幾個情境題組。")
    return out


def blk_text(q):
    """題幹區塊裡的文字（表格、方框、程式碼），用來檢查題目有沒有把填空題的答案寫出來。"""
    out = []
    for b in (q.get("blk") or []):
        if not isinstance(b, dict):
            continue
        if b.get("t") == "table":
            out.extend(str(c) for r in (b.get("rows") or []) if isinstance(r, list) for c in r)
        elif b.get("t") in ("box", "pre"):
            out.append(str(b.get("text", "")))
    return "\n".join(out)


def fill_notes(valid, case_of, default_cmp):
    """填空題的提醒（格式沒問題，但值得出題的人再看一眼）。default_cmp：config.fillCmp，沒填就是 nocase。"""
    out = []
    vq = {q["n"]: q for q in valid}

    for q in valid:
        if q.get("type") != "fill":
            continue
        n, where = q["n"], f"第 {q['n']} 題"
        cmp_ = q.get("cmp") or default_cmp

        def has(ans, text, cmp_=cmp_):
            """ans 有沒有原樣出現在 text 裡：大小寫照這題的比對方式（exact 的題目，大小寫不同就不算照抄）；
            前後不能緊接英數字，免得 88 對到 1988。"""
            a = fill_base(ans)
            if len(a) < 2 or not text:
                return False
            return re.search(r"(?<![0-9A-Za-z])" + re.escape(a) + r"(?![0-9A-Za-z])", fill_base(text), 0 if cmp_ == "exact" else re.I) is not None

        ans = q["ans"].strip()
        alts = [x.strip() for x in q.get("alts", []) if x.strip()]
        if len(alts) > 10:
            out.append(f"{where}：alts 超過 10 個，頁面只用前 10 個。")
        unused = [f for f in ("o", "a", "items", "groups", "pairs") if f in q]
        if unused:
            out.append(f"{where}：填空題用不到 {'、'.join(unused)}，頁面會略過。")
        seen = {fill_norm(ans, cmp_): ans}
        for a in alts:
            k = fill_norm(a, cmp_)
            if k in seen:
                why = "只差大小寫，這題不分大小寫" if fill_norm(a, "exact") != fill_norm(seen[k], "exact") else "寫法相同"
                out.append(f"{where}：alts 的「{a}」和「{seen[k]}」{why}，不用列。")
            else:
                seen[k] = a
                if fill_loose(a) == fill_loose(ans):
                    out.append(f"{where}：alts 的「{a}」和標準答案「{ans}」只差符號、空白或字尾的 s。請確認這個寫法在真實系統裡真的也對，不是為了放寬判定才加的。")
        if len(ans) > FILL_LONG:
            out.append(f"{where}：答案有 {len(ans)} 個字，超過 {FILL_LONG} 個字。填空題適合一個名稱、一個數字或一個路徑；整行指令的正確寫法太多，建議只問其中一段。")
        if re.search(r"[\u3400-\u9fff]", ans):
            out.append(f"{where}：答案裡有中文字。中文名詞常常不只一種寫法，請確認 alts 列齊了，或改用其他題型。")
        both = [ans] + alts
        if any(has(a, q.get("q", "")) or has(a, blk_text(q)) for a in both):
            out.append(f"{where}：答案原樣出現在題目文字或題幹區塊裡，學員照抄就會對。")
        cs = case_of.get(n)
        if cs:
            if any(has(a, cs.get("text", "")) for a in both):
                out.append(f"{where}：答案原樣出現在情境題組「{cs['title']}」的情境文字裡，學員照抄就會對。")
            members = cs.get("qs", [])
            for m in members:
                if m == n or m not in vq:
                    continue
                o = vq[m]
                parts = [o.get("q", ""), blk_text(o)] + [str(x) for x in (o.get("o") or [])] + [str(x) for x in (o.get("items") or [])] \
                    + [str(x) for p in (o.get("pairs") or []) if isinstance(p, list) for x in p]
                if any(has(a, "\n".join(parts)) for a in both):
                    out.append(f"{where}：答案出現在同一個情境題組第 {m} 題的題目或選項裡，同一組的題目會連續出現，學員看得到。")
                elif members.index(m) < members.index(n) and any(has(a, o.get("e", "")) for a in both):
                    out.append(f"{where}：答案出現在同一個情境題組前面第 {m} 題的解析裡，學員做完第 {m} 題就看得到。")
    return out


def set_notes(sets, valid):
    """卷別的提醒：沒有題目的卷、同一卷裡卷內題號重複、整卷都是附加題、沒有卷別的題庫題目。"""
    out = []
    for k, name in sets.items():
        mine = [q for q in valid if ch_key(q.get("set")) == k]
        if not mine:
            out.append(f"卷別「{name}」沒有任何題目。"); continue
        if all(flag01(q.get("add")) for q in mine):
            out.append(f"卷別「{name}」的題目都是附加題（add），整套模擬考不會出現這一卷。")
        seen = {}
        for q in mine:
            key = (flag01(q.get("add")), str(q.get("no", q["n"])).strip())
            if key in seen:
                out.append(f"卷別「{name}」{'的附加題' if key[0] else ''}裡第 {seen[key]} 題和第 {q['n']} 題的卷內題號 no 都是「{key[1]}」，畫面上會分不出來。")
            else:
                seen[key] = q["n"]
    bank = [q for q in valid if q["n"] < 1000]
    loose = [q["n"] for q in bank if "set" not in q]
    if loose:
        out.append(f"有 {len(loose)} 題題庫題目沒有卷別 set（例如第 {'、'.join(map(str, loose[:5]))} 題），題庫地圖會放在「其他題庫題目」，整套模擬考和卷別篩選都不會出到它們。")
    return out


def chapter_notes(chapters, live_q, live_ab):
    """章節的提醒：沒標章節的題目、沒有題目的章節、正式考試題數比題庫多。只算可以作答的題目。"""
    out = []
    untagged = [f"第 {q['n']} 題" for q in live_q if "ch" not in q] + [f"縮寫題 {r['abbr'].strip()}" for r in live_ab if "ch" not in r]
    if untagged:
        out.append(f"有 {len(untagged)} 題沒有標章節 ch（{'、'.join(untagged[:6])}{' 等' if len(untagged) > 6 else ''}）：練習時算「未標章節」，模擬考「照正式考試」出題時不會抽到。教材本來就沒分到章節的題目可以不標。")
    for k, name, ex in chapters:
        nq = sum(1 for q in live_q if ch_key(q.get("ch")) == k)
        na = sum(1 for r in live_ab if ch_key(r.get("ch")) == k)
        if not nq and not na:
            out.append(f"章節「{name}」沒有任何題目。")
        elif ex > nq:
            out.append(f"章節「{name}」正式考試是 {ex} 題，但題庫只有 {nq} 題（不算縮寫題）：模擬考「照正式考試」出題時，這一章最多只出得到 {nq} 題。")
    with_exam = [name for _, name, ex in chapters if ex > 0]
    if with_exam and len(with_exam) < len(chapters):
        miss = [name for _, name, ex in chapters if ex == 0]
        out.append(f"只有部分章節填了正式考試題數 exam：{'、'.join(miss)} 沒填，模擬考「照正式考試」出題時不會抽到這些章節。")
    return out


def has_blk_fig(q):
    """題幹區塊裡有沒有圖（img 或 svg 區塊）。"""
    return any(isinstance(b, dict) and b.get("t") in ("img", "svg") for b in (q.get("blk") or []))


def quality(qs, case_of=None, multi_count=False):
    """不影響格式、但會影響出題品質的提醒。case_of：{題號: 情境題組}，題目在有附圖的情境題組裡時，提到「圖」不提醒。
    multi_count：config.multiCount 開著時，頁面會寫出複選題要選幾個，不再提醒題目要註明「選出所有正確答案」。"""
    case_of = case_of or {}
    out = []
    # 練習時選項順序會自動打亂，所以不檢查答案位置；但「正確答案最長」這個線索打亂也還在。
    mcq = [q for q in qs if q.get("type", "mcq") == "mcq"]
    longest = [q for q in mcq if len(q["o"][q["a"]]) > max(len(x) for i, x in enumerate(q["o"]) if i != q["a"]) * 1.25]
    if len(mcq) >= 6 and len(longest) / len(mcq) > 0.5:
        out.append(f"品質：{len(longest)}/{len(mcq)} 題單選題的正確答案明顯是最長的選項，學員會挑最長的猜。請把干擾選項寫得一樣具體。")
    for q in qs:
        t = q.get("type", "mcq")
        where = f"第 {q['n']} 題"
        if t in ("mcq", "multi") and any(re.search(r"以上皆(是|非)|皆是|皆非|all of the above|none of the above", x, re.I) for x in q["o"]):
            out.append(f"品質：{where} 用了「以上皆是／皆非」類的選項，建議改成具體的敘述。")
        if t == "multi":
            if len(q["a"]) == len(q["o"]):
                out.append(f"品質：{where} 複選題的選項全部都是正確答案。")
            elif len(q["a"]) == 1:
                out.append(f"提醒：{where} 複選題只有一個正確答案（允許，但建議偶爾為之）。")
            if not multi_count and not re.search(r"選出所有|所有正確|哪些", q["q"]):
                out.append(f"提醒：{where} 複選題的題目建議註明「（選出所有正確答案）」。")
        e = q.get("e", "")
        if re.search(FIG_WORDS, e + q.get("q", "")) and not (q.get("img") or q.get("eimg") or any(q.get("oimg") or []) or has_blk_fig(q) or (case_of.get(q["n"]) or {}).get("img")):
            out.append(f"提醒：{where} 的題目或解析提到圖，但沒有附圖。")
    no_trap = [q["n"] for q in qs if q.get("e") and "容易卡住的地方" not in q["e"]]
    if no_trap and len(no_trap) / max(1, len(qs)) > 0.3:
        out.append(f"提醒：有 {len(no_trap)} 題的解析沒有「容易卡住的地方」段落（例如第 {'、'.join(map(str, no_trap[:5]))} 題）。")
    return out


def read_text(path, what):
    """讀文字檔。找不到、是資料夾、不是 UTF-8 時給一句看得懂的話，不丟 traceback。
    用 utf-8-sig：Windows 記事本存的 UTF-8 檔開頭有 BOM，JSON 解析會把它當成錯誤。"""
    p = Path(path)
    if not p.exists():
        sys.exit(f"找不到{what}：{path}")
    if p.is_dir():
        sys.exit(f"{what}要是一個檔案，{path} 是資料夾。")
    try:
        return p.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        sys.exit(f"{what} {path} 不是 UTF-8 編碼。請用 UTF-8 重新存檔（記事本：另存新檔，編碼選 UTF-8）。")
    except OSError as e:
        sys.exit(f"讀不到{what} {path}：{e.strerror or e}")


def read_json(path, what):
    text = read_text(path, what)
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        sys.exit(f"{what}不是合法的 JSON：第 {e.lineno} 行第 {e.colno} 字，{e.msg}")


def as_list(bank, key):
    """題庫裡某個陣列欄位；不是陣列時當成空的（格式錯誤由 validate 回報）。"""
    v = bank.get(key)
    return v if isinstance(v, list) else []


# 練習簿主頁「匯出題庫」存下的檔案（引擎版本 2026-12-20 起），格式見 references/schema.md 第 11 節：
# {"format": "mock-exam-bank", "formatVersion": 1, "engine", "id", "title", "exportedAt", "bank": {...}, "images": {...},
#  "extras": [...]（可省略）, "extraGroups": [...]（可省略）}
BANK_FORMAT = "mock-exam-bank"
BANK_FORMAT_VERSION = 1


def read_bank_file(obj, path):
    """obj 是匯出的題庫檔時拆開包裝，回傳 (bank, images, meta)；是一般的題庫 JSON 時回傳 None。
    看得出是別種檔案（作答紀錄備份）、版本太新或內容壞掉時，直接結束並說明。"""
    if not isinstance(obj, dict):
        return None
    fmt = obj.get("format")
    if fmt == "mock-exam-progress":
        sys.exit(f"{path} 是「備份作答紀錄」匯出的作答紀錄，不是題庫。題庫請在練習簿主頁按「匯出題庫」存下來，或用 --extract 讀練習簿的 HTML。")
    if fmt != BANK_FORMAT:
        return None
    ver = obj.get("formatVersion")
    if not is_int(ver) or ver < 1:
        sys.exit(f"{path} 的 formatVersion 要是 1 以上的整數，看不出是哪一版匯出的題庫檔。")
    if ver > BANK_FORMAT_VERSION:
        sys.exit(f"{path} 是比較新版的練習簿匯出的（formatVersion {ver}），這份 build.py 只讀得懂 {BANK_FORMAT_VERSION}。請先更新 skill（重新安裝）再試。")
    bank = obj.get("bank")
    if not isinstance(bank, dict):
        sys.exit(f"{path} 裡的 bank 要是 {{ }} 物件，取不出題庫。")
    images = obj.get("images")
    if images is None:
        images = {}
    if not isinstance(images, dict):
        sys.exit(f'{path} 裡的 images 要是 {{ }} 物件：{{"圖片代號": "data:image/…" 或路徑}}。')
    extras, groups = obj.get("extras"), obj.get("extraGroups")
    meta = {"engine": obj["engine"] if s(obj.get("engine")) else "",
            "exportedAt": obj["exportedAt"] if s(obj.get("exportedAt")) else "",
            "extras": extras if isinstance(extras, list) else [],
            "extraGroups": groups if isinstance(groups, list) else []}
    return bank, images, meta


def export_desc(meta):
    """「引擎版本 2026-12-20，2026-12-20T03:00:00Z 匯出」這類說明；兩樣都沒有時回傳空字串。"""
    parts = ([f"引擎版本 {meta['engine']}"] if meta["engine"] else []) + ([f"{meta['exportedAt']} 匯出"] if meta["exportedAt"] else [])
    return "（" + "，".join(parts) + "）" if parts else ""


def extras_desc(meta):
    """「補充題 3 題、自訂題組 1 組」；都沒有時回傳空字串。"""
    parts = ([f"補充題 {len(meta['extras'])} 題"] if meta["extras"] else []) + ([f"自訂題組 {len(meta['extraGroups'])} 組"] if meta["extraGroups"] else [])
    return "、".join(parts)


def load_images(folder, wanted):
    imgs, notes = {}, []
    if not folder:
        return imgs, notes
    if not Path(folder).is_dir():
        sys.exit(f"找不到圖片資料夾：{folder}")
    try:
        from PIL import Image
    except Exception:
        Image = None
    files = {p.stem: p for p in sorted(Path(folder).iterdir()) if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")}
    for key, p in files.items():
        if key not in wanted:
            notes.append(f"圖片 {p.name} 沒有被任何題目用到，沒有放進練習簿。")
            continue
        data = p.read_bytes()
        ext = p.suffix.lower()
        if ext == ".svg":
            mime = "image/svg+xml"
        elif Image is not None and ext in (".png", ".jpg", ".jpeg") :
            im = Image.open(io.BytesIO(data))
            im.thumbnail((1800, 1800))
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGBA")
            buf = io.BytesIO()
            im.save(buf, "WEBP", quality=82, method=6)
            if buf.tell() < len(data):
                data, mime = buf.getvalue(), "image/webp"
            else:
                mime = mimetypes.guess_type(p.name)[0]
        else:
            mime = mimetypes.guess_type(p.name)[0] or "image/png"
        imgs[key] = f"data:{mime};base64," + base64.b64encode(data).decode()
    return imgs, notes


def _js_to_json(src):
    """把 JS 物件／陣列字面值（鍵沒有引號、單引號字串、結尾逗號）轉成 JSON。只轉換資料，不執行任何程式。"""
    out, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if c in "\"'":
            j, buf = i + 1, []
            while j < n and src[j] != c:
                if src[j] == "\\":
                    buf.append(src[j:j + 2]); j += 2; continue
                buf.append(src[j]); j += 1
            body = "".join(buf)
            if c == "'":
                body = body.replace("\\'", "'").replace('"', '\\"')
            out.append('"' + body + '"'); i = j + 1; continue
        if c.isalpha() or c in "_$":
            j = i
            while j < n and (src[j].isalnum() or src[j] in "_$"):
                j += 1
            k = j
            while k < n and src[k] in " \t\r\n":
                k += 1
            word = src[i:j]
            out.append('"' + word + '"' if k < n and src[k] == ":" and (not out or out[-1].strip()[-1:] in "{,") else word)
            i = j; continue
        if c == ",":
            k = i + 1
            while k < n and src[k] in " \t\r\n":
                k += 1
            if k < n and src[k] in "]}":
                i += 1; continue
        out.append(c); i += 1
    return "".join(out)


def _literal_end(t, i):
    depth, j, n = 0, i, len(t)
    while j < n:
        c = t[j]
        if c in "\"'`":
            j += 1
            while j < n and t[j] != c:
                j += 2 if t[j] == "\\" else 1
        elif c in "[{(":
            depth += 1
        elif c in "]})":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    raise ValueError("括號沒有成對")


def _decode_after(t, marker):
    i = t.find(marker)
    if i < 0:
        return None
    i += len(marker)
    try:
        return json.JSONDecoder().raw_decode(t, i)[0]
    except json.JSONDecodeError:
        return json.loads(_js_to_json(t[i:_literal_end(t, i)]))


def dump_summary(src, bank, imgs, out):
    nc = len(bank["cases"]) if isinstance(bank.get("cases"), list) else 0
    ns = len(bank["sets"]) if isinstance(bank.get("sets"), list) else 0
    return (f"已從{src}取出 {len(as_list(bank, 'questions'))} 題、縮寫 {len(as_list(bank, 'abbr'))} 個"
            f"{f'、情境題組 {nc} 組' if nc else ''}{f'、卷別 {ns} 卷' if ns else ''}、圖片 {len(imgs)} 張到 {out}/")


def extract_export(text, path, out):
    """練習簿主頁「匯出題庫」存下的檔案拆成 bank.json、images.json；有作答者在頁面上新增的補充題或自訂題組時，另外寫 extras.json。"""
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as e:
        sys.exit(f"{path} 不是合法的 JSON：第 {e.lineno} 行第 {e.colno} 字，{e.msg}")
    got = read_bank_file(obj, path)
    if got is None:
        if isinstance(obj, dict) and ("questions" in obj or "config" in obj):
            sys.exit(f"{path} 已經是題庫 JSON（bank.json 的格式），不用取出，直接用 --bank 產生練習簿。")
        sys.exit(f'看不出 {path} 是什麼：不是練習簿的 HTML，也不是練習簿主頁「匯出題庫」存下的檔案（format 要是 "{BANK_FORMAT}"）。')
    bank, imgs, meta = got
    out.mkdir(parents=True, exist_ok=True)
    (out / "bank.json").write_text(json.dumps(bank, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "images.json").write_text(json.dumps(imgs, ensure_ascii=False), encoding="utf-8")
    print(dump_summary("匯出的題庫檔" + export_desc(meta), bank, imgs, out))
    mine = extras_desc(meta)
    if mine:
        ex = out / "extras.json"
        ex.write_text(json.dumps({"extras": meta["extras"], "extraGroups": meta["extraGroups"]}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"另外把作答者在頁面上新增的{mine}寫進 {ex}。它們不在 bank.json 裡；要收進正式題庫，"
              "照 SKILL.md「把作答者新增的補充題收進題庫」改寫成題庫的題目（對照表見 references/schema.md 第 11 節）。")
    for line in fig_report("", bank):
        print(line)


def extract(html_path, dump_dir):
    """從練習簿 HTML 取出題庫。新版讀資料區塊；舊版（題目寫在程式裡）盡量轉成新格式並沿用作答紀錄的 key。
    也接受練習簿主頁「匯出題庫」存下的 JSON 檔（extract_export）。"""
    t = read_text(html_path, "練習簿")
    out = Path(dump_dir)
    if t.lstrip().startswith(("{", "[")):
        extract_export(t, html_path, out)
        return
    out.mkdir(parents=True, exist_ok=True)
    m = re.search(r'<script type="application/json" id="bank">\n(.*?)\n</script>', t, re.S)
    if m and not m.group(1).strip().startswith("__"):
        bank = json.loads(m.group(1))
        mi = re.search(r'<script type="application/json" id="bank-images">\n(.*?)\n</script>', t, re.S)
        imgs = json.loads(mi.group(1)) if mi and not mi.group(1).strip().startswith("__") else {}
        kind = "新版"
    else:
        q = _decode_after(t, "const Q = ")
        if q is None:
            sys.exit("看不出這是練習簿：找不到題庫資料區塊，也找不到舊版的 const Q。")
        imgs = _decode_after(t, "const IMG = ") or {}
        abbr_raw = _decode_after(t, "const ABBR = ") or []
        groups = _decode_after(t, "const GROUPS = ") or []
        g = lambda pat, d="": (re.search(pat, t, re.S).group(1).strip() if re.search(pat, t, re.S) else d)
        key = g(r'const KEY = "([^"]+)"')
        sk = {"local": key, "aiLocal": g(r'const AIKEY = "([^"]+)"'),
              "remote": g(r'"/([A-Za-z0-9_.~:@+-]+-progress)"'), "inbox": g(r'"/([A-Za-z0-9_.~:@+-]+-inbox)"'),
              "aiRemote": g(r'"/([A-Za-z0-9_.~:@+-]+)-" \+ Math\.floor\(n / 100\)')}
        cid = re.sub(r"[^a-z0-9-]", "-", re.sub(r"-progress-v\d+$", "", key.lower())).strip("-")[:40] or "workbook"
        config = {"id": cid if len(cid) >= 2 else "workbook", "title": g(r"<title>([^<]*)</title>", "練習簿"),
                  "subtitle": "", "mainLabel": g(r'const TYPE_NAME = \{mcq:"([^"]+)"', "選擇題"),
                  "passLine": int(g(r"參考及格線 (\d+)%", "80")), "passNote": "", "pace": int(g(r'pace:(\d+)', "60")),
                  "examNote": g(r'<p class="note">(正式考試是[^$<]*?)\$\{'),
                  "aiRole": g(r'AI_RULES = "你是 ?(.+?)，要替'), "aiTerms": g(r"用繁體中文（?[^，]*?）?，(.+?)。\\n"),
                  "aiBasis": g(r"\\n- (依.+?)。如果你認為"), "abbrScope": g(r"說明這個縮寫是什麼、在 ?(.+?) ?中會出現在什麼情境"),
                  "storageKeys": {k: v for k, v in sk.items() if v}}
        abbr = [{"cat": r[0], "abbr": r[1], "full": r[2], "alts": r[3], "e": r[4]} if isinstance(r, list) else r for r in abbr_raw]
        bank = {"config": config, "questions": q, "abbr": abbr, "groups": groups}
        kind = "舊版"
    if not isinstance(bank, dict):
        sys.exit("這份練習簿的題庫資料區塊不是 { } 物件，取不出題庫。")
    (out / "bank.json").write_text(json.dumps(bank, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "images.json").write_text(json.dumps(imgs, ensure_ascii=False), encoding="utf-8")
    print(dump_summary(f"{kind}練習簿", bank, imgs, out))
    if kind == "舊版":
        print("提醒：config 是從舊程式推測的，請檢查 title、subtitle、aiRole 等欄位；storageKeys 沿用舊的作答紀錄，不要刪。")
    for line in fig_report(t, bank):
        print(line)


def fig_report(html, bank):
    """舊版練習簿用 const FIGS 放圖表、題目文字寫 [[fig:代號]]。--extract 不會轉換，列出要手動處理的題目。"""
    has_figs = re.search(r"\bconst\s+FIGS\s*=", html) is not None
    hits = []
    for q in bank.get("questions", []) if isinstance(bank, dict) else []:
        if not isinstance(q, dict):
            continue
        where = fig_fields(q)
        if where:
            codes = sorted(set(FIG_RE.findall(json.dumps({f: q.get(f) for f, _ in FIG_FIELDS}, ensure_ascii=False))))
            n = q.get("n")
            hits.append(f"第 {n} 題（{'、'.join(where)}{'：' + '、'.join(codes) if codes else ''}）" if isinstance(n, int) else f"題號不明的題目（{'、'.join(where)}）")
    if not has_figs and not hits:
        return []
    out = []
    if has_figs:
        keys = []
        try:
            figs = _decode_after(html, "const FIGS = ")
            keys = list(figs) if isinstance(figs, dict) else []
        except Exception:
            keys = []
        out.append("提醒：這份練習簿用 const FIGS 放圖表" + (f"（{len(keys)} 個：{'、'.join(keys[:10])}{' 等' if len(keys) > 10 else ''}）" if keys else "")
                   + "。--extract 不會轉換這些圖表，取出的 images.json 裡沒有它們，新版引擎也不會顯示。")
    if hits:
        out.append(f"提醒：下列 {len(hits)} 題的文字裡有 [[fig:…]]，要手動處理：{'；'.join(hits)}。")
    out.append("提醒：做法是題目文字裡的表格改寫成題幹區塊 blk 的 table，把 [[fig:…]] 換成 {{0}}（格式見 references/schema.md 2.7）；"
               "選項本身是表格時，把每個表格輸出成圖片（同一題的選項圖片用同一個畫布寬度），放進 --images 的資料夾，改用 oimg（選項圖片）引用，"
               "再把文字裡的 [[fig:…]] 換成簡短說明（例如「表 1：兩個 input 欄、一個 output 欄」）。改完用 --check 確認沒有遺漏，圖片的格式見 references/schema.md 第 9 節。")
    return out


def embed(tpl, block_id, obj):
    text = json.dumps(obj, ensure_ascii=False, indent=1).replace("</", "<\\/")
    pat = re.compile(r'(<script type="application/json" id="' + re.escape(block_id) + r'">\n)(.*?)(\n</script>)', re.S)
    if not pat.search(tpl):
        sys.exit(f"範本裡找不到 id=\"{block_id}\" 的資料區塊。")
    return pat.sub(lambda m: m.group(1) + text + m.group(3), tpl, count=1)


def main():
    ap = argparse.ArgumentParser(description="把題庫 JSON 塞進練習簿範本")
    ap.add_argument("--bank", help="題庫 JSON 檔（也可以是練習簿主頁「匯出題庫」存下的檔案，圖片跟著檔案走）")
    ap.add_argument("--images", help="圖片資料夾（檔名去掉副檔名 = 圖片代號）")
    ap.add_argument("--images-json", help="圖片對照表 JSON（{代號: data URI 或路徑}），例如 --extract 取出的 images.json")
    ap.add_argument("--extract", help="從現有的練習簿 HTML（或主頁「匯出題庫」存下的 JSON 檔）取出題庫")
    ap.add_argument("--dump", help="--extract 的輸出資料夾")
    ap.add_argument("--template", default=str(DEFAULT_TEMPLATE), help="範本 HTML")
    ap.add_argument("--out", help="輸出的 HTML")
    ap.add_argument("--check", action="store_true", help="只檢查，不產生檔案")
    ap.add_argument("--force", action="store_true", help="有錯誤也產生檔案")
    args = ap.parse_args()
    if args.extract:
        extract(args.extract, args.dump or "extracted")
        return
    if not args.bank:
        sys.exit("要指定 --bank 題庫檔（或用 --extract 取出現有練習簿的題庫）。")

    bank = read_json(args.bank, "題庫")
    # 練習簿主頁「匯出題庫」存下的檔案：拆開包裝，裡面的圖片當成最底層的圖片來源（--images、--images-json 給的同名圖片優先）
    pack = read_bank_file(bank, args.bank)
    pack_imgs, pack_meta = {}, None
    if pack:
        bank, pack_imgs, pack_meta = pack
        print(f"讀入練習簿匯出的題庫檔{export_desc(pack_meta)}。")
    if not isinstance(bank, dict):
        # 最外層不是物件時沒有東西可以檢查，--force 也產生不了能用的練習簿
        sys.exit("錯誤：題庫最外層要是一個 { } 物件，裡面放 config、questions、abbr、groups。")
    # 題目附圖 img、解析附圖 eimg、選項圖片 oimg、題幹區塊 blk 裡的 img 區塊、情境題組的附圖 img 用到的代號；只有這些圖會放進練習簿
    wanted = {k for q in as_list(bank, "questions") if isinstance(q, dict) for f in ("img", "eimg", "oimg")
              for k in (q.get(f) if isinstance(q.get(f), list) else []) if isinstance(k, str)}
    wanted |= {b["img"] for q in as_list(bank, "questions") if isinstance(q, dict) for b in (q.get("blk") if isinstance(q.get("blk"), list) else [])
               if isinstance(b, dict) and b.get("t") == "img" and isinstance(b.get("img"), str)}
    wanted |= {k for c in (bank.get("cases") if isinstance(bank.get("cases"), list) else []) if isinstance(c, dict)
               for k in (c.get("img") if isinstance(c.get("img"), list) else []) if isinstance(k, str)}
    imgs, img_notes = {}, []
    if pack_meta is not None:
        unused = [k for k in pack_imgs if k not in wanted]
        if unused:
            img_notes.append(f"匯出的題庫檔裡有 {len(unused)} 張圖沒有被題目用到，沒有放進練習簿。")
        imgs.update({k: v for k, v in pack_imgs.items() if k in wanted and isinstance(v, str) and v})
        mine = extras_desc(pack_meta)
        if mine:
            img_notes.append(f"匯出的題庫檔裡另外有作答者在頁面上新增的{mine}（extras、extraGroups），沒有放進練習簿。"
                             "要收進正式題庫，先用 --extract 取出 extras.json，再照 SKILL.md「把作答者新增的補充題收進題庫」改寫成題庫的題目。")
    folder_imgs, folder_notes = load_images(args.images, wanted)
    imgs.update(folder_imgs)
    img_notes += folder_notes
    if args.images_json:
        extra = read_json(args.images_json, "圖片對照表（--images-json）")
        if not isinstance(extra, dict):
            sys.exit('圖片對照表（--images-json）要是一個 { } 物件：{"圖片代號": "data:image/…" 或路徑}。')
        unused = [k for k in extra if k not in wanted]
        if unused:
            img_notes.append(f"images.json 有 {len(unused)} 張圖沒有被題目用到，沒有放進練習簿。")
        imgs.update({k: v for k, v in extra.items() if k in wanted and isinstance(v, str) and v})
    errors, notes, nvoid = validate(bank, set(imgs))
    notes = img_notes + notes + oimg_width_notes(bank, imgs)

    qs = [q for q in as_list(bank, "questions") if isinstance(q, dict)]
    mix = Counter(q.get("type") if isinstance(q.get("type"), str) else "mcq" for q in qs)
    print("題型：" + "、".join(f"{TYPE_ZH.get(k, k)} {v}" for k, v in mix.items()) + f"、縮寫 {len(as_list(bank, 'abbr'))}、易混淆組 {len(as_list(bank, 'groups'))}"
          + (f"、情境題組 {len(bank['cases'])}" if isinstance(bank.get("cases"), list) and bank["cases"] else "")
          + (f"、章節 {len(bank['chapters'])}" if isinstance(bank.get("chapters"), list) and bank["chapters"] else "")
          + (f"、卷別 {len(bank['sets'])}" if isinstance(bank.get("sets"), list) and bank["sets"] else "")
          + (f"、不可作答 {nvoid}" if nvoid else ""))
    for e in errors:
        print("錯誤：" + e)
    for n in notes:
        print(n if n.startswith(("品質：", "提醒：")) else "提醒：" + n)
    if not errors:
        print("格式檢查通過。")
    if args.check:
        sys.exit(1 if errors else 0)
    if not args.out:
        sys.exit("要指定 --out 輸出檔名。")
    if errors and not args.force:
        sys.exit(f"有 {len(errors)} 個錯誤，沒有產生檔案。修正後再執行，或加 --force。")

    tpl = read_text(args.template, "範本")
    tpl = embed(tpl, "bank", bank)
    tpl = embed(tpl, "bank-images", imgs)
    cfg = bank.get("config")
    title = (cfg.get("title") if isinstance(cfg, dict) else None)
    title = title if isinstance(title, str) and title.strip() else "模擬考練習簿"
    tpl = re.sub(r"<title>.*?</title>", lambda m: "<title>" + title.replace("&", "&amp;").replace("<", "&lt;") + "</title>", tpl, count=1)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(tpl, encoding="utf-8")
    print(f"已產生 {out}（{out.stat().st_size / 1024:.0f} KB）")


if __name__ == "__main__":
    main()
