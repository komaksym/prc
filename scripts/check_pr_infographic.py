#!/usr/bin/env python3
"""Require every pull request body to embed a valid infographic image.

Reads the PR description from ``PR_BODY`` or ``--body-file`` and verifies at
least one embedded Markdown image or HTML ``<img>`` points to an allowed
infographic URL:

- Repo blob URL with ``?raw=true`` (checked against ``--repo-root`` when given)
- ``https://raw.githubusercontent.com/...`` image URL
- ``https://github.com/user-attachments/assets/...`` URL
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")
MARKDOWN_IMAGE_RE = re.compile(
    r"!\[[^\]]*\]\(\s*(?:<([^>\s]+)>|([^\s)]+))(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)"
)
REMEDIATION = (
    "Embed an infographic image in the PR body using a committed repo blob URL "
    "(https://github.com/<org>/<repo>/blob/<branch>/<path>.png?raw=true), "
    "a https://raw.githubusercontent.com/... image URL, or a GitHub "
    "https://github.com/user-attachments/assets/... upload."
)


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    matched_url: str | None = None
    matched_path: Path | None = None
    reasons: tuple[str, ...] = ()


class _ImgSrcParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.srcs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "img":
            return
        for key, value in attrs:
            if key.lower() == "src" and value:
                self.srcs.append(value.strip())


def extract_image_urls(body: str) -> list[str]:
    urls: list[str] = []
    for match in MARKDOWN_IMAGE_RE.finditer(body):
        url = (match.group(1) or match.group(2) or "").strip()
        if url:
            urls.append(url)
    parser = _ImgSrcParser()
    parser.feed(body)
    urls.extend(parser.srcs)
    return urls


def _has_image_extension(path: str) -> bool:
    return path.lower().endswith(IMAGE_EXTENSIONS)


def _resolve_repo_blob_file(repo_root: Path, rest_segments: list[str]) -> Path | None:
    resolved_root = repo_root.resolve()
    # Branch refs may contain slashes (e.g. t3/ci-require-pr-infographic), so test
    # every non-empty suffix after at least one ref segment.
    for split_index in range(1, len(rest_segments)):
        rel_segments = rest_segments[split_index:]
        if any(seg in ("", ".", "..") for seg in rel_segments):
            continue
        candidate = (resolved_root.joinpath(*rel_segments)).resolve()
        try:
            candidate.relative_to(resolved_root)
        except ValueError:
            continue
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    return None


def _validate_url(url: str, repo_root: Path | None) -> tuple[bool, str, Path | None]:
    if url.startswith("file://") or url.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", url):
        return False, f"local path is not allowed: {url}", None

    parsed = urlsplit(url)
    if parsed.scheme != "https":
        return False, f"non-HTTPS or relative image URL is not allowed: {url}", None

    host = parsed.netloc.lower()
    path = unquote(parsed.path)
    segments = [seg for seg in path.split("/") if seg]

    if host == "github.com":
        if len(segments) >= 3 and segments[0] == "user-attachments" and segments[1] == "assets":
            return True, "github user-attachments asset", None

        if len(segments) >= 5 and segments[2] == "blob":
            if not _has_image_extension(path):
                return (
                    False,
                    f"repo blob URL must point to a {', '.join(IMAGE_EXTENSIONS)} image: {url}",
                    None,
                )
            raw_values = parse_qs(parsed.query).get("raw", [])
            if "true" not in raw_values:
                return False, f"repo blob URL must include ?raw=true: {url}", None
            if repo_root is not None:
                resolved = _resolve_repo_blob_file(repo_root, segments[3:])
                if resolved is None:
                    return (
                        False,
                        f"committed file for repo blob URL was not found or is empty under {repo_root}: {url}",
                        None,
                    )
                return True, "committed repo blob image", resolved
            return True, "repo blob image", None

        return False, f"unsupported github.com image URL: {url}", None

    if host == "raw.githubusercontent.com":
        if len(segments) >= 4 and _has_image_extension(path):
            return True, "raw.githubusercontent.com image", None
        return (
            False,
            f"raw.githubusercontent.com URL must point to a {', '.join(IMAGE_EXTENSIONS)} image: {url}",
            None,
        )

    return False, f"unsupported image host ({host}): {url}", None


def validate_pr_body(body: str, repo_root: Path | None = None) -> CheckResult:
    if not body.strip():
        return CheckResult(ok=False, reasons=("PR body is empty.",))

    urls = extract_image_urls(body)
    if not urls:
        return CheckResult(
            ok=False,
            reasons=("No Markdown image (![alt](url)) or HTML <img src=...> found in PR body.",),
        )

    reasons: list[str] = []
    for url in urls:
        ok, detail, matched_path = _validate_url(url, repo_root)
        if ok:
            return CheckResult(ok=True, matched_url=url, matched_path=matched_path)
        reasons.append(detail)

    return CheckResult(ok=False, reasons=tuple(reasons))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify that a PR body embeds a valid infographic image."
    )
    parser.add_argument(
        "--body-file",
        type=Path,
        default=None,
        help="Path to a file containing the PR body (defaults to PR_BODY environment variable).",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Optional repository root used to verify committed repo blob URLs exist and are non-empty.",
    )
    args = parser.parse_args(argv)

    if args.body_file is not None:
        if not args.body_file.is_file():
            print(f"FAIL: PR body file not found: {args.body_file}", file=sys.stderr)
            return 1
        body = args.body_file.read_text(encoding="utf-8")
    else:
        body = os.environ.get("PR_BODY", "")

    result = validate_pr_body(body, repo_root=args.repo_root)
    if not result.ok:
        print("FAIL: PR body is missing a valid infographic image.", file=sys.stderr)
        for reason in result.reasons:
            print(f"  - {reason}", file=sys.stderr)
        print(f"Remediation: {REMEDIATION}", file=sys.stderr)
        return 1

    detail = f" (verified file: {result.matched_path})" if result.matched_path is not None else ""
    print(f"PASS: found valid PR infographic image: {result.matched_url}{detail}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
