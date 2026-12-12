"""Render an offline architecture article, plate and narrated film from a pinned PRC map."""

import argparse
import json
import os
import re
import subprocess
from dataclasses import dataclass
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from prc.explainer.voice import KokoroBackend
from prc.gitutil import read_blob


@dataclass(frozen=True)
class Part:
    art: str
    label: str
    title: str
    summary: str
    body: str
    speech: str
    refs: list[tuple[str, int, int, str]]

    def evidence(self, repo: Path, head: str, project: str) -> str:
        if not self.refs:
            raise ValueError(f"No sources for {self.label}")
        blocks = []
        for path, start, end, match in self.refs:
            lines = read_blob(repo, f"{head}:{path}").decode().splitlines()
            excerpt = "\n".join(lines[start - 1 : end])
            if not (1 <= start <= end <= len(lines) and match and match in excerpt):
                raise ValueError(f"Stale evidence at {path}:{start}-{end}")
            href = f"{project}/blob/{head}/{quote(path)}#L{start}-L{end}"
            blocks.append(
                f'<a href="{href}"><b>{escape(path)} · lines {start}–{end}</b></a>'
                f"<pre>{escape(excerpt)}</pre>"
            )
        return "".join(blocks)


def drawing(name: str) -> str:
    pins = "".join(f'<path d="M{x} 34v-12 M{x} 126v12"/>' for x in range(108, 217, 12))
    cells = "".join(
        f'<rect x="{x}" y="{y}" width="19" height="13" rx="2" fill="{"#ef8056" if (x + y) % 3 == 0 else "#9cd6cb"}"/>'
        for x in range(78, 245, 25)
        for y in range(48, 117, 19)
    )
    sheets = "".join(
        f'<g transform="translate({x} {y})"><path fill="{fill}" d="M0 0h101l23 23v63H0z"/><path d="M101 0v23h23 M16 25h54 M16 39h88 M16 53h64 M16 67h78"/></g>'
        for x, y, fill in [(78, 49, "#79beb2"), (91, 35, "#c0e0d9"), (104, 21, "#fffaf0")]
    )
    paths = {
        "layers": sheets
        + '<circle cx="218" cy="99" r="20" fill="#ef8056"/><path d="M209 99h18m-9-9v18"/>',
        "adapter": '<path d="M50 46h46q18 0 18 18v1q0 15 18 15h138 M50 114h46q18 0 18-18v-1q0-15 18-15 M253 68l17 12-17 12"/><circle cx="50" cy="46" r="13" fill="#ef8056"/><path fill="#9cd6cb" d="M36 100h28v28H36z"/><path fill="#fffaf0" d="M140 31h57v98h-57z"/><path d="M152 53h33 M152 107h33 M152 80h33" stroke="#dc5327" stroke-width="7"/>',
        "chip": pins
        + '<rect x="91" y="34" width="138" height="92" rx="8" fill="#9cd6cb"/><rect x="109" y="47" width="102" height="66" rx="4" fill="#fffaf0"/><path fill="#ef8056" d="M122 59h32v42h-32z M165 59h32v17h-32z M165 84h32v17h-32z"/><path d="M43 58h48 M43 102h48 M229 80h48"/><circle cx="43" cy="58" r="6"/><circle cx="43" cy="102" r="6"/>',
        "input": '<path fill="#9cd6cb" d="M95 26h143v52h-16v17l-22-17H95z"/><path fill="#fffaf0" d="M53 62h127v49H95l-20 15v-15H53z"/><path d="M117 44h95 M73 80h85 M73 94h50"/>'
        + "".join(
            f'<rect x="{x}" y="111" width="16" height="16" fill="#ef8056"/>'
            for x in range(146, 263, 24)
        ),
        "memory": pins
        + '<rect x="63" y="34" width="194" height="92" rx="7" fill="#fffaf0"/>'
        + cells,
        "output": '<path d="M38 80h192 M106 80q32 0 32-24t32-24h60 M106 80q32 0 32 24t32 24h60"/><circle cx="106" cy="80" r="10" fill="#ef8056"/><circle cx="244" cy="32" r="14" fill="#9cd6cb"/><path fill="#fffaf0" d="M230 66h28v28h-28z"/><path fill="#ef8056" d="M244 110l18 18-18 18-18-18z"/>',
    }
    return f'<svg aria-hidden="true" viewBox="0 0 320 160" fill="none" stroke="#143832" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round">{paths[name]}</svg>'


STYLE = """
*{box-sizing:border-box}
body{margin:0 auto;background:#faf7ed;color:#123831;font:20px/1.5 Arial,sans-serif}
article{max-width:1060px;margin:auto;padding:5vw 6%}
header,footer,h2{font:bold 15px Arial;letter-spacing:2px;text-transform:uppercase;border-top:2px solid;padding:16px 0}
h1,h3{font:normal clamp(40px,6vw,78px)/1.07 Georgia;letter-spacing:-.04em;margin:20px 0}
h3{font-size:clamp(30px,4vw,48px)}
p{max-width:68ch;margin:12px 0 24px}
.lead{font:normal clamp(22px,3vw,30px)/1.4 Georgia;max-width:54ch}
h2{margin:45px 0 0;color:#a33c1b}
section{display:grid;grid-template-columns:30% 1fr;gap:4%;border-top:1px solid #becac3;padding:35px 0}
small,summary{font:bold 16px Arial;color:#006c5f}
summary{cursor:pointer;padding:12px 0}
summary:hover{text-decoration:underline}
section div{min-width:0}
b,pre{font:15px/1.6 monospace;overflow-wrap:anywhere;white-space:pre-wrap}
pre{padding:18px;background:#e6eee6}
nav{display:flex;flex-wrap:wrap;gap:12px 24px;margin-top:35px}
a{color:#006c5f;text-underline-offset:5px}
@media(max-width:680px){section{display:block}svg{max-width:230px}body{font-size:18px}}
.plate,.film{width:1440px;padding:60px 75px}
.plate main{display:grid;grid-template-columns:repeat(3,1fr);gap:30px}
.plate section{display:block;position:relative;text-align:center;padding:10px 0}
.plate section:not(:last-child):after{content:'⟶';position:absolute;right:-42px;top:82px;font-size:42px}
.plate h3{font-size:33px;margin:6px 0}
.plate small,.film small{font-size:21px}
.plate svg{display:block;width:85%;margin:auto}
.plate h2{margin-top:24px}
.plate p{margin:0;max-width:none}
.plate footer{margin-top:32px;font-size:13px}
.film{height:810px;display:grid;grid-template-columns:46% 54%;align-items:center}
.film header,.film footer{grid-column:span 2;font-size:21px}
.film h1{font-size:78px}
.film p{font-size:31px}
"""


def render(board: Path, map_path: Path, repo: Path, out: Path) -> None:
    from playwright.sync_api import sync_playwright

    source = json.loads(map_path.read_text())
    spec = json.loads(board.read_text())
    head = source["head_sha"]
    if head != spec["head"] or not re.fullmatch("[a-f0-9]{40}", head):
        raise ValueError("Board and PRC map must pin the same commit")
    parts = [Part(**item) for item in spec["parts"]]
    groups = spec["sections"]
    if not groups or len(parts) != 3 * len(groups):
        raise ValueError("Each row needs three components")
    title = escape(spec["title"])
    doc = f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><style>{STYLE}</style>'
    url = source["url"]
    if not re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+", url):
        raise ValueError("Expected a GitHub pull request URL")
    project = url.rsplit("/pull/", 1)[0]
    evidence = [part.evidence(repo, head, project) for part in parts]
    commit = f"{project}/commit/{head}"
    mast = f"""<header>Architecture review &nbsp; / &nbsp; <a href="{url}">{escape(source["pr"])}</a> &nbsp; · &nbsp; <a href="{commit}">{head[:9]}</a></header>"""
    hero = f'{mast}<h1>{title}</h1><p class="lead">{escape(spec["intro"])}</p>'
    article = (
        doc
        + "<article>"
        + hero
        + "<nav>"
        + "".join(f'<a href="#part{i}">{escape(p.label)}</a>' for i, p in enumerate(parts))
        + "</nav>"
    )
    plate = doc + '<div class="plate">' + hero
    frames = []
    for i, part in enumerate(parts):
        if i % 3 == 0:
            row = f"<h2>{escape(groups[i // 3])}</h2>"
            article += row
            plate += row + "<main>"
        art = drawing(part.art)
        label = f"<small>{i + 1:02} &nbsp; / &nbsp; {escape(part.label)}</small>"
        heading = escape(part.title)
        summary = escape(part.summary)
        article += f'<section id="part{i}">{art}<div>{label}<h3>{heading}</h3><p>{escape(part.body)}</p><details><summary>Inspect {escape(part.label.lower())} evidence</summary>{evidence[i]}</details></div></section>'
        plate += f"<section>{art}{label}<h3>{heading}</h3><p>{summary}</p></section>"
        if i % 3 == 2:
            plate += "</main>"
        frames.append(
            f'{doc}<div class="film">{mast}<div>{label}<h1>{heading}</h1><p>{summary}</p></div>{art}<footer>{title} &nbsp; / &nbsp; {escape(groups[i // 3])}</footer></div>'
        )
    plate += (
        "<footer>"
        + " &nbsp; · &nbsp; ".join(
            f"{i + 1:02} {escape(Path(p.refs[0][0]).name)} L{p.refs[0][1]}"
            for i, p in enumerate(parts)
        )
        + "</footer></div>"
    )
    out.mkdir(parents=True, exist_ok=True)
    (out / "page.html").write_text(article + "</article></html>")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page(
                offline=True, viewport={"width": 1440, "height": 810}, device_scale_factor=2
            )
            page.set_content(plate)
            page.screenshot(path=out / "infographic.png", full_page=True)
            for i, frame in enumerate(frames):
                page.set_content(frame)
                page.screenshot(path=work / f"{i}.png")
            browser.close()
        narrate(parts, work, out)


def narrate(parts: list[Part], work: Path, out: Path) -> None:
    os.environ["HF_HUB_OFFLINE"] = "1"
    voice = KokoroBackend("af_heart")
    clips = []
    for i, part in enumerate(parts):
        duration = voice.synth(part.speech, work / f"{i}.wav") + 0.65
        clip = f"{i}.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-loop",
                "1",
                "-framerate",
                "30",
                "-i",
                f"{i}.png",
                "-i",
                f"{i}.wav",
                "-af",
                "adelay=250,apad",
                "-vf",
                f"scale=1920:1080,fade=in:d=0.2:color=0xfaf7ed,fade=out:st={duration - 0.25}:d=0.2:color=0xfaf7ed",
                "-t",
                str(duration),
                "-pix_fmt",
                "yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-c:a",
                "aac",
                clip,
            ],
            cwd=work,
            check=True,
        )
        clips.append(f"file {clip}\n")
    (work / "playlist").write_text("".join(clips))
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "concat",
            "-i",
            "playlist",
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(out.resolve() / "video.mp4"),
        ],
        cwd=work,
        check=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    for flag in ("--map", "--git-dir", "--out"):
        parser.add_argument(flag, type=Path, required=True)
    args = parser.parse_args()
    render(args.board, args.map, args.git_dir, args.out)
