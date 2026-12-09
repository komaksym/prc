#!/usr/bin/env python3
"""Verify that a rendered explainer video has an audible audio track.

Uses ffmpeg's volumedetect filter to reject videos with no audio stream or a
silent track (such as a `--voice none` preview whose AAC stream still exists).
Exit 0 prints a JSON loudness receipt; exit 1 prints an actionable error.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MIN_MAX_VOLUME_DB = -50.0
FIX_GUIDANCE = (
    "re-render with --voice kokoro or --voice say; never hand off --voice none as a narrated demo"
)
MAX_VOLUME_RE = re.compile(r"max_volume:\s*(-?(?:\d+(?:\.\d+)?|inf))\s*dB")
MEAN_VOLUME_RE = re.compile(r"mean_volume:\s*(-?(?:\d+(?:\.\d+)?|inf))\s*dB")


@dataclass(frozen=True)
class LoudnessResult:
    path: str
    max_volume_db: float
    mean_volume_db: float
    threshold_db: float


def parse_volumedetect(stderr: str) -> tuple[float, float] | None:
    max_match = MAX_VOLUME_RE.search(stderr)
    mean_match = MEAN_VOLUME_RE.search(stderr)
    if max_match is None or mean_match is None:
        return None
    return float(max_match.group(1)), float(mean_match.group(1))


def measure_audio_loudness(
    video: Path, min_max_volume_db: float = DEFAULT_MIN_MAX_VOLUME_DB
) -> LoudnessResult:
    if not video.is_file():
        raise RuntimeError(f"video file not found: {video}")
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("ffmpeg is not installed on PATH")

    proc = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-nostats",
            "-i",
            str(video),
            "-vn",
            "-af",
            "volumedetect",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        detail = proc.stderr.strip() or f"exit status {proc.returncode}"
        if "does not contain any stream" in proc.stderr:
            raise RuntimeError(f"no audio stream detected in {video}; {FIX_GUIDANCE}\n{detail}")
        raise RuntimeError(
            f"ffmpeg failed while inspecting {video} (exit {proc.returncode}): {detail}"
        )

    parsed = parse_volumedetect(proc.stderr)
    if parsed is None:
        raise RuntimeError(f"no audio stream detected in {video}; {FIX_GUIDANCE}")

    max_db, mean_db = parsed
    if max_db <= min_max_volume_db:
        raise RuntimeError(
            f"silent audio track in {video} "
            f"(max_volume={max_db:.1f} dB <= {min_max_volume_db:.1f} dB, "
            f"mean_volume={mean_db:.1f} dB); {FIX_GUIDANCE}"
        )

    return LoudnessResult(
        path=str(video),
        max_volume_db=max_db,
        mean_volume_db=mean_db,
        threshold_db=min_max_volume_db,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify that a rendered video contains audible audio (rejects silent --voice none tracks)."
    )
    parser.add_argument("video", type=Path, help="Path to the rendered video file.")
    parser.add_argument(
        "--min-max-volume-db",
        type=float,
        default=DEFAULT_MIN_MAX_VOLUME_DB,
        help="Minimum required max_volume in dB (default: -50.0).",
    )
    args = parser.parse_args(argv)

    try:
        result = measure_audio_loudness(args.video, min_max_volume_db=args.min_max_volume_db)
    except RuntimeError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    print(
        json.dumps(
            {
                "status": "PASS",
                "path": result.path,
                "max_volume_db": result.max_volume_db,
                "mean_volume_db": result.mean_volume_db,
                "threshold_db": result.threshold_db,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
