"""Review stops shared by the clickable page and the local drawing."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from prc.explainer.check import shown_files
from prc.explainer.preflight import cited_refs


@dataclass(frozen=True)
class Stop:
    scene: int
    title: str
    path: str
    line: int
    tests: tuple[tuple[str, int], ...]
    added: int
    removed: int
    excerpt: list[dict[str, Any]]


@dataclass(frozen=True)
class Review:
    stops: tuple[Stop, ...]
    cited: int
    total: int

    @property
    def coverage(self) -> str:
        scope = "Partial coverage" if self.cited < self.total else "Scene coverage"
        return f"{scope} · Scenes cite {self.cited} of {self.total} changed files"


def review(board: dict[str, Any], m: dict[str, Any]) -> Review:
    files = {f["path"]: f for f in m.get("files", [])}
    changed = {
        (path, -row["old"] if row["op"] == "-" else row["new"]): (hunk["lines"], n)
        for path, file in files.items()
        for hunk in file.get("hunks", [])
        for n, row in enumerate(hunk["lines"])
        if row.get("op") in ("+", "-") and row["text"].strip()
    }
    stops: list[Stop] = []
    seen: set[str] = set()
    symbols = {(s["path"], s["qualname"].rsplit(".", 1)[-1]) for s in m.get("symbols", [])}
    test_calls: dict[str, dict[str, int]] = {}
    for (path, line), (rows, pos) in changed.items():
        if line > 0 and files[path].get("kind") == "test":
            for name in re.findall(r"\b(\w+)\s*\(", rows[pos]["text"]):
                test_calls.setdefault(name, {}).setdefault(path, line)
    for index, scene in enumerate(board["scenes"]):
        refs = cited_refs({"scenes": [scene]})
        order = [c["line"] for c in scene.get("cite", [])]
        rank = {ref: i for i, ref in enumerate(order)}
        ordered = sorted(refs, key=lambda ref: (rank.get(f"{ref[0]}:{ref[1]}", len(rank)), ref))
        tests = [(p, n) for p, n in ordered if p in files and files[p].get("kind") == "test"]
        for cite in scene.get("cite", []):
            name = cite.get("match")
            if (cite["line"].rsplit(":", 1)[0], name) not in symbols:
                continue
            for test, n in test_calls.get(name, {}).items():
                if all(p != test for p, _ in tests):
                    tests.append((test, n))
        for path, line in ordered:
            if (path, line) not in changed or path in seen or (path, line) in tests:
                continue
            groups = scene.get("groups", [])
            title = (
                " · ".join(g["title"] for g in groups[:2]) or scene.get("label") or Path(path).name
            )
            file = files[path]
            rows, hit = changed[path, line]
            stops.append(
                Stop(
                    index,
                    title,
                    path,
                    line,
                    tuple(tests),
                    file.get("added", 0),
                    file.get("removed", 0),
                    rows[max(0, hit - 4) : hit + 6],
                )
            )
            seen.add(path)
            break
        if len(stops) == 5:
            break
    return Review(tuple(stops), len(shown_files(board) & files.keys()), len(files))
