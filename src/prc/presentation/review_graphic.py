"""Render the selected review stops locally, with the same OCR gate as supplied PNGs."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from prc.explainer.review import Review
from prc.presentation.infographic import BriefLine, InfographicBrief

DISCLOSURE = "Generated locally by PRC"


def brief(m: dict[str, Any], review: Review) -> InfographicBrief:
    title = str(m["title"]).replace("`", "")
    lines = [BriefLine("headline", title), BriefLine("subtitle", "Where to review")]
    for stop in review.stops:
        lines.extend(
            (
                BriefLine("panel", stop.title),
                BriefLine("item", Path(stop.path).name),
                BriefLine("row", f"{stop.added} added   {stop.removed} removed"),
            )
        )
    if not review.stops:
        lines.append(BriefLine("label", "No changed source lines cited"))
    lines.extend(
        (
            BriefLine("legend", "Line changes per file"),
            BriefLine("footer", review.coverage),
            BriefLine("note", DISCLOSURE),
        )
    )
    return InfographicBrief(title, tuple(lines), mode="review")


def draw(review: Review, info: InfographicBrief, path: Path) -> None:
    from playwright.sync_api import sync_playwright

    labels = iter(html.escape(line.text) for line in info.lines)
    content = f"<h1>{next(labels)}</h1><h2>{next(labels)}</h2>"
    largest = max((s.added + s.removed for s in review.stops), default=0) or 1
    for stop in review.stops:
        added, removed = stop.added / largest, stop.removed / largest
        content += (
            f"<section><div>{next(labels)}</div><code>{next(labels)}</code>"
            f"<aside><div>{next(labels)}</div><figure>"
            f"<i style='width:{added:.4%}'></i><b style='width:{removed:.4%}'></b>"
            "</figure></aside></section>"
        )
    if not review.stops:
        content += f"<section>{next(labels)}</section>"
    content += f"<p>{next(labels)}</p><footer>{next(labels)}<span>{next(labels)}</span></footer>"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        page.set_content(
            """<!doctype html><meta charset="utf-8"><style>
            * { box-sizing:border-box; margin:0 }
            body { background:#06090e; color:#f8fafc; font:34px Arial; padding:68px 90px }
            h1 { font:64px Georgia; margin-bottom:30px }
            h2 { font:42px Georgia; color:#58c4dd; margin-bottom:24px }
            section { height:126px; border-top:2px solid #354050; display:grid;
              grid-template-columns:42% 34% 24%; align-items:center }
            code { color:#f0c65a; font:30px Menlo,monospace }
            aside { font:30px Arial }
            figure { display:flex; background:#253344; height:15px; margin-top:14px }
            i { background:#83c167 } b { background:#fc6255 }
            p { margin-top:16px; text-align:right; color:#bcd2e0; font-size:29px }
            footer { position:absolute; bottom:65px; left:90px; right:90px;
              display:flex; justify-content:space-between; color:#58c4dd }
            span { color:#bccad7; font-size:28px }
            h1, section>div, code { white-space:nowrap; padding-right:22px }
        </style>"""
            + content
        )
        page.evaluate("""() => {
          for (const e of document.querySelectorAll('h1, section>div, code')) {
            while (e.scrollWidth > e.clientWidth && parseFloat(getComputedStyle(e).fontSize) > 20)
              e.style.fontSize = (parseFloat(getComputedStyle(e).fontSize) - 1) + 'px';
          }
        }""")
        page.screenshot(path=str(path))
        browser.close()
