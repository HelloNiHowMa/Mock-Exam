"""瀏覽器回歸測試的共用設定。

每個測試用一個新的瀏覽器 context（獨立的 localStorage），練習簿從 tests/fixtures/banks 的合成題庫
用 scripts/build.py 現場產生。範本預設是 assets/template.html，設 MOCK_EXAM_TEMPLATE 可以換成別的範本
（例如修正前的版本，用來確認測試在舊版會失敗）。所有對外連線都擋掉，確認練習簿離線可用。
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures"
TEMPLATE = Path(os.environ.get("MOCK_EXAM_TEMPLATE", ROOT / "assets" / "template.html"))


@pytest.fixture(scope="session")
def workbook(tmp_path_factory):
    """workbook("basic-v1") → 用目前的範本產生的練習簿 file:// 網址。"""
    out_dir = tmp_path_factory.mktemp("workbooks")
    cache = {}

    def get(name):
        if name not in cache:
            out = out_dir / f"{name}.html"
            # "example" 是 repo 內建的範例題庫（七種題型都有），其他是 tests/fixtures/banks 的合成題庫
            src = ["--bank", str(ROOT / "assets" / "example-bank.json"), "--images", str(ROOT / "assets" / "example-images")] \
                if name == "example" else ["--bank", str(FIX / "banks" / f"{name}.json")]
            r = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "build.py"), *src, "--template", str(TEMPLATE), "--out", str(out)],
                capture_output=True, text=True)
            assert r.returncode == 0, r.stdout + r.stderr
            cache[name] = out.as_uri()
        return cache[name]
    return get


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        exe = os.environ.get("CHROME_PATH")
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if exe else p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def ctx(browser):
    c = browser.new_context(accept_downloads=True)
    c.set_default_timeout(8000)
    c.route("**/*", lambda route: route.continue_() if route.request.url.startswith("file:") else route.abort())
    errors = []
    c.on("page", lambda p: p.on("pageerror", lambda e: errors.append(str(e))))
    yield c
    c.close()
    assert not errors, "頁面上有未處理的 JavaScript 錯誤：" + "；".join(errors)
