"""prc doctor: one line per dependency, ok or missing, with the install command."""

from __future__ import annotations

import os
import shutil

from prc.presentation import infographic


def _ffmpeg() -> str:
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return "ffmpeg ok"

    return "ffmpeg missing. Install it (for example `brew install ffmpeg`)."


def _chromium() -> str:
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return (
            "chromium missing. Run `uv sync --extra video` "
            "(or `pip install 'prc[video]'`), then `playwright install chromium`."
        )

    from playwright.sync_api import sync_playwright

    try:
        with sync_playwright() as driver:
            driver.chromium.launch().close()
    except Exception as error:  # noqa: BLE001
        return (
            f"chromium missing ({str(error).splitlines()[0]}). Run `playwright install chromium`."
        )

    return "chromium ok"


def _voice() -> str:
    from prc.explainer.voice import KOKORO_INSTALL_HINT, SAY, available

    parts = []
    parts.append(
        "kokoro ok"
        if available("kokoro")
        else "kokoro missing (voice packages or spaCy `en_core_web_sm` unavailable). "
        + KOKORO_INSTALL_HINT
    )
    parts.append("say ok" if available("say") else f"say missing ({SAY} not on this machine)")
    parts.append("none ok (silent estimate, always works)")

    return "voice " + ", ".join(parts)


def _tesseract() -> str:
    version = infographic.tesseract_version()
    if not version:
        return (
            "tesseract missing or unavailable. "
            "With a board, `prc explain` exits 2 and publishes no infographic. "
            "Install it (for example `brew install tesseract`)."
        )
    return f"{version} ok"


def _token() -> str:
    return "GITHUB_TOKEN " + ("set" if os.environ.get("GITHUB_TOKEN") else "unset")


def report() -> str:
    import sys

    lines = [
        f"python {sys.version.split()[0]} ok",
        _ffmpeg(),
        _chromium(),
        _tesseract(),
        _voice(),
        _token(),
    ]

    return "\n".join(lines) + "\n"
