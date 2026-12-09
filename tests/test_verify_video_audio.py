"""Regression tests blocking silent (--voice none) or unverified video handoffs."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "verify_video_audio.py"
EXPLAIN_SKILL = REPO / ".agents" / "skills" / "verify" / "features" / "explain.md"
AGENTS_MD = REPO / "AGENTS.md"
FIX_GUIDANCE = (
    "re-render with --voice kokoro or --voice say; never hand off --voice none as a narrated demo"
)


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe is None:
        pytest.fail("ffmpeg is required for video audio verification tests")
    return exe


def _make_video(out: Path, audio_filter: str | None) -> None:
    cmd = [
        _ffmpeg(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=160x90:d=1:r=30",
    ]
    if audio_filter is None:
        cmd.extend(["-an", "-c:v", "libx264", "-t", "1", str(out)])
    else:
        cmd.extend(
            [
                "-f",
                "lavfi",
                "-i",
                audio_filter,
                "-t",
                "1",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                str(out),
            ]
        )
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def _run_verifier(video: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(video)],
        capture_output=True,
        text=True,
    )


def test_rejects_silent_aac_mp4(tmp_path: Path) -> None:
    """2026-12-09 incident: --voice none wrote a silent AAC track that passed stream-only ffprobe."""
    video = tmp_path / "silent.mp4"
    _make_video(video, "anullsrc=r=44100:cl=mono")

    result = _run_verifier(video)

    assert result.returncode == 1, result.stdout + result.stderr
    assert FIX_GUIDANCE in result.stderr


def test_rejects_video_without_audio_stream(tmp_path: Path) -> None:
    video = tmp_path / "no_audio.mp4"
    _make_video(video, None)

    result = _run_verifier(video)

    assert result.returncode == 1, result.stdout + result.stderr
    assert FIX_GUIDANCE in result.stderr


def test_accepts_audible_aac_mp4(tmp_path: Path) -> None:
    video = tmp_path / "audible.mp4"
    _make_video(video, "sine=frequency=440:duration=1")

    result = _run_verifier(video)

    assert result.returncode == 0, result.stdout + result.stderr
    receipt = json.loads(result.stdout)
    assert receipt["status"] == "PASS"
    assert isinstance(receipt["max_volume_db"], float)
    assert isinstance(receipt["mean_volume_db"], float)
    assert receipt["max_volume_db"] > -50.0


def test_docs_require_audio_verifier_and_independent_verifier() -> None:
    explain_text = EXPLAIN_SKILL.read_text(encoding="utf-8")
    agents_text = AGENTS_MD.read_text(encoding="utf-8")

    for path_label, text in (
        (".agents/skills/verify/features/explain.md", explain_text),
        ("AGENTS.md", agents_text),
    ):
        assert "scripts/verify_video_audio.py" in text, (
            f"{path_label} must require scripts/verify_video_audio.py"
        )
        assert "independent verifier" in text.lower(), (
            f"{path_label} must require an independent verifier before human-facing video handoff"
        )

    assert "tests/test_verify_video_audio.py" in agents_text
