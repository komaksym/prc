"""Sorting (3Blue1Brown geometric System View) look: registration, CLI, SVG primitives, and transitions."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from prc.cli import build_parser
from prc.explainer.themes import LOOKS, look
from prc.tones import SORTING, TONES, key_pairs


def _sorting_board() -> tuple[dict[str, Any], dict[str, Any]]:
    """Minimal System View board with pipeline, gate/check, and error/bin groups + an arrow."""
    m: dict[str, Any] = {
        "pr": "acme/demo#42",
        "url": "https://github.com/acme/demo/pull/42",
        "title": "Add structured error sorting",
        "author": "alice",
        "base_sha": "1111111111111111111111111111111111111111",
        "head_sha": "2222222222222222222222222222222222222222",
        "brief": {
            "files": [{"path": "loader.py", "kind": "code", "added": 4, "removed": 1}],
            "checks": [],
            "mismatches": [],
            "look_first": [],
        },
        "files": [
            {
                "path": "loader.py",
                "kind": "code",
                "status": "modified",
                "language": "python",
                "added": 4,
                "removed": 1,
                "hunks": [
                    {
                        "old_start": 1,
                        "new_start": 1,
                        "lines": [
                            {"op": "+", "old": None, "new": 1, "text": "def load_file():"},
                            {"op": "+", "old": None, "new": 2, "text": "def check_jobs():"},
                            {
                                "op": "+",
                                "old": None,
                                "new": 3,
                                "text": "class ReadError(Exception):",
                            },
                            {"op": "+", "old": None, "new": 4, "text": "    pass"},
                        ],
                    }
                ],
            }
        ],
        "symbols": [],
        "edges": [],
    }
    board: dict[str, Any] = {
        "name": "sorting-test",
        "scenes": [
            {
                "type": "title",
                "kicker": "Merged pull request",
                "say": ["This change routes loader failures into typed error bins."],
            },
            {
                "type": "groups",
                "groups": [
                    {
                        "id": "g_pipe",
                        "title": "compose loader",
                        "sub": "loader.py: reads the stack file",
                        "col": 0,
                        "row": True,
                        "items": [{"id": "i_load", "text": "load_file"}],
                    },
                    {
                        "id": "g_gate",
                        "title": "init job check",
                        "sub": "loader.py: checks each job",
                        "col": 1,
                        "row": True,
                        "items": [{"id": "i_chk", "text": "check_jobs"}],
                    },
                    {
                        "id": "g_bin",
                        "title": "compose errors",
                        "sub": "loader.py: typed error bin",
                        "col": 2,
                        "row": True,
                        "items": [{"id": "i_err", "text": "ReadError"}],
                    },
                ],
                "cite": [
                    {"line": "loader.py:1", "match": "def load_file"},
                    {"line": "loader.py:2", "match": "def check_jobs"},
                    {"line": "loader.py:3", "match": "class ReadError"},
                ],
                "say": ["The loader checks each job and routes failures to the error bin."],
                "cues": [
                    {"at": "checks each job", "do": "arrow", "from": "g_pipe", "to": "g_gate"},
                    {"at": "routes failures", "do": "arrow", "from": "g_gate", "to": "g_bin"},
                ],
            },
        ],
    }
    return m, board


def test_sorting_look_registered_and_accepted_by_cli() -> None:
    assert "sorting" in LOOKS
    theme = look("sorting")
    assert theme.ink == "sorting"
    assert theme.color_scheme == "dark"
    css = theme.css()
    assert "--prc-look: sorting" in css
    assert "#000000" in css

    pairs = key_pairs("sorting")
    assert [c for _, c in pairs] == [SORTING[tone] for tone in TONES]

    args = build_parser().parse_args(["explain", "--source", "fixture:shop", "--look", "sorting"])
    assert args.look == "sorting"


def test_sorting_renders_geometric_primitives_and_seek_safe_tokens(tmp_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    from prc.explainer.check import verify_board
    from prc.explainer.page import render_page
    from prc.explainer.render import render
    from prc.explainer.voice import NoneBackend

    m, board = _sorting_board()
    facts = verify_board(board, m)
    render(board, m, facts, tmp_path, NoneBackend(), None, keys_only=True, look_name="sorting")
    render_page(board, m, tmp_path, board["duration"], has_video=False, look_name="sorting")

    scene1 = board["scenes"][1]
    t_mid = (scene1["start"] + scene1["end"]) / 2
    t_later = min(scene1["end"] - 0.5, t_mid + 0.6)

    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        page.goto((tmp_path / "player.html").as_uri())
        page.wait_for_function("window.ready === true")

        bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
        assert bg == "rgb(0, 0, 0)"

        # Verify zero overlap across the scene 0 -> scene 1 transition boundary.
        cut = float(scene1["start"])
        both = []
        for k in range(31):
            t = cut - 0.6 + k * 0.04
            shown = page.evaluate(
                f"seek({t}), [...document.querySelectorAll('.scene')]"
                ".map(s => parseFloat(s.style.opacity) || 0).filter(o => o > 0.02).length"
            )
            if shown > 1:
                both.append(round(t, 2))
        assert both == [], f"two scenes visible at once under sorting look at {both}"

        # Inspect geometric SVG primitives in System View scene 1.
        shapes = page.evaluate(
            f"""seek({t_mid}), ({{
                rects: document.querySelectorAll('[data-sorting-shape="node"] rect').length,
                diamonds: document.querySelectorAll('[data-sorting-shape="diamond"] polygon').length,
                bins_path: document.querySelectorAll('[data-sorting-shape="bin"] path').length,
                bins_ellipse: document.querySelectorAll('[data-sorting-shape="bin"] ellipse').length,
                tokens: document.querySelectorAll('[data-sorting-token="1"]').length,
            }})"""
        )
        assert shapes["rects"] >= 1
        assert shapes["diamonds"] >= 1
        assert shapes["bins_path"] >= 1
        assert shapes["bins_ellipse"] >= 1
        assert shapes["tokens"] >= 1

        # Verify seek-safe animated token motion: moves between t_mid and t_later, returns identically on re-seek.
        pos_a = page.evaluate(
            f"seek({t_mid}), [...document.querySelectorAll('[data-sorting-token=\"1\"]')].map(e => e.getAttribute('transform'))"
        )
        pos_b = page.evaluate(
            f"seek({t_later}), [...document.querySelectorAll('[data-sorting-token=\"1\"]')].map(e => e.getAttribute('transform'))"
        )
        pos_a_again = page.evaluate(
            f"seek({t_mid}), [...document.querySelectorAll('[data-sorting-token=\"1\"]')].map(e => e.getAttribute('transform'))"
        )
        assert pos_a != pos_b, "sorting tokens did not move along edges over time"
        assert pos_a == pos_a_again, "sorting token position is not deterministic on reverse seek"

        # Verify page.html keeps GitHub receipt links clickable.
        page.goto((tmp_path / "page.html").as_uri())
        page.locator("#next").click()
        page.wait_for_selector("#receipts a[href^='https://github.com/']")
        hrefs = page.evaluate(
            "[...document.querySelectorAll('#receipts a')].map(a => a.getAttribute('href'))"
        )
        assert len(hrefs) == 3
        assert all(h and h.startswith("https://github.com/acme/demo/") for h in hrefs)
        browser.close()


def test_dark_look_remains_unchanged_without_sorting_svg_layer(tmp_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    from prc.explainer.check import verify_board
    from prc.explainer.render import render
    from prc.explainer.voice import NoneBackend

    m, board = _sorting_board()
    facts = verify_board(board, m)
    render(board, m, facts, tmp_path, NoneBackend(), None, keys_only=True, look_name="dark")

    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        page.goto((tmp_path / "player.html").as_uri())
        page.wait_for_function("window.ready === true")
        counts = page.evaluate(
            """({
                layers: document.querySelectorAll('.sort-layer').length,
                tokens: document.querySelectorAll('[data-sorting-token]').length,
            })"""
        )
        browser.close()
    assert counts == {"layers": 0, "tokens": 0}


def test_sorting_look_recorded_in_board_json_roundtrip(tmp_path: Path) -> None:
    m, board = _sorting_board()
    board_path = tmp_path / "board.json"
    map_path = tmp_path / "map.json"
    board_path.write_text(json.dumps(board))
    map_path.write_text(json.dumps(m))
    from prc.explainer.render import render_board
    from prc.explainer.voice import NoneBackend

    rendered = render_board(
        board_path, map_path, tmp_path / "out", NoneBackend(), look_name="sorting"
    )
    assert rendered.duration > 0
    assert "--prc-look: sorting" in (tmp_path / "out" / "player.html").read_text()
