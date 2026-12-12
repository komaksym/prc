from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from prc.explainer.review import review


def test_related_test_requires_a_matching_call_and_uses_the_changed_line() -> None:
    def file(path: str, kind: str, text: str) -> dict[str, object]:
        return {
            "path": path,
            "kind": kind,
            "hunks": [{"lines": [{"op": "+", "new": 7, "text": text}]}],
        }

    board = {
        "scenes": [
            {
                "type": "groups",
                "cite": [
                    {"line": "app.py:7", "match": "parse_message"},
                    {"line": "lib.py:7", "match": "float32"},
                ],
            }
        ]
    }
    plan = review(
        board,
        {
            "symbols": [{"path": "app.py", "qualname": "parse_message"}],
            "files": [
                file("app.py", "code", "def parse_message():"),
                file("lib.py", "code", "dtype = float32"),
                file("other.py", "test", "assert reparse_message().float32()"),
                file("test.py", "test", "assert parse_message()"),
            ],
        },
    )
    assert plan.stops[0].tests == (("test.py", 7),)
    assert plan.cited == 2 and plan.total == 4


def test_local_review_bundle(tmp_path: Path) -> None:
    board = Path(__file__).parent / "data/boards/shop.json"
    command = [
        sys.executable,
        "-m",
        "prc.cli",
        "explain",
        "--source",
        "fixture:shop",
        "--store",
        str(tmp_path / "store"),
        "--out",
        str(tmp_path / "out"),
        "--board",
        str(board),
        "--voice",
        "none",
        "--look",
        "sorting",
        "--infographic",
        "local",
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    out = Path(json.loads(result.stdout)["out"])
    run = json.loads((out / "run.json").read_text())
    source = json.loads((out / "map.json").read_text())
    info = run["infographic"]
    assert info["verdict"] == "pass"
    assert (
        info["published_sha256"]
        == hashlib.sha256((out / "infographic.png").read_bytes()).hexdigest()
    )
    brief = json.loads((out / "infographic/brief.json").read_text())
    assert any("changed files" in line["text"] for line in brief["lines"])
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto((out / "page.html").as_uri())
        first = page.locator("#priorities article").first
        assert first.locator("tr.hk-add").first.is_visible()
        assert "apply_discount" in first.inner_text()
        assert (first.locator("tr.hk-del a").first.get_attribute("href") or "").startswith(
            f"https://github.com/{source['pr'].split('#')[0]}/blob/{source['base_sha']}/"
        )
        test = first.get_by_role("link", name="tests/test_cart.py:9")
        assert (test.get_attribute("href") or "").endswith(
            f"/blob/{source['head_sha']}/tests/test_cart.py#L9"
        )
        first.locator("button").click()
        assert page.locator("#counter").inner_text().startswith("Scene 2 ")
        page.screenshot(path=str(out / "review.png"))
        browser.close()
