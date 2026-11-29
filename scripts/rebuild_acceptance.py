"""Rebuild the acceptance videos with a given prc binary, then run the listening gate.

Each case replays the command recorded in its render-identity.json. The previous
output is saved under <acceptance>/before-<tag>/<case>/ after a successful render.
With --candidates DIR, the recorded --infographic flags are replaced by every
DIR/<case>/candidate-NN.png, in the order drawn.
The saved cli.json records an absolute output path for the review hub.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("acceptance", type=Path)
    parser.add_argument("--prc", type=Path, required=True)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--before", required=True, help="tag for the saved previous outputs")
    parser.add_argument("--candidates", type=Path, help="folder with <case>/candidate-NN.png")
    parser.add_argument("cases", nargs="+")
    args = parser.parse_args()
    args.acceptance = args.acceptance.resolve()
    args.prc = args.prc.resolve()
    args.wheel = args.wheel.resolve()
    if args.candidates is not None:
        args.candidates = args.candidates.resolve()
    binary_hash = hashlib.sha256(args.prc.read_bytes()).hexdigest()
    wheel_hash = hashlib.sha256(args.wheel.read_bytes()).hexdigest()
    failed = []
    for case in args.cases:
        folder = args.acceptance / case
        identity_path = folder / "render-identity.json"
        identity = json.loads(identity_path.read_text())
        cwd = Path(identity["cwd"]).resolve()
        out = cwd / identity["out"]
        saved = args.acceptance / f"before-{args.before}" / case
        command = [str(args.prc), *identity["command"][1:]]
        if args.candidates is not None:
            drawn = sorted((args.candidates / case).glob("candidate-[0-9][0-9].png"))
            if not drawn:
                failed.append(f"{case}: no candidates in {args.candidates / case}")
                continue
            command = without_infographics(command)
            for png in drawn:
                command += ["--infographic", str(png.resolve())]
            identity["infographic_candidates"] = {
                png.name: hashlib.sha256(png.read_bytes()).hexdigest() for png in drawn
            }
        started = datetime.now(UTC).isoformat()
        backup = saved / "output"
        had_output = out.exists()
        if backup.exists():
            failed.append(f"{case}: backup already exists at {backup}")
            continue
        saved.mkdir(parents=True, exist_ok=True)
        shutil.copy(identity_path, saved / "render-identity.json")
        if had_output:
            shutil.move(out, backup)
        rendered = False
        try:
            render = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
            (folder / "render.log").write_text(render.stderr)
            if render.returncode != 0:
                failed.append(f"{case}: explain exited {render.returncode}")
                continue
            result = json.loads(render.stdout)
            run = (cwd / result["out"]).resolve()
            if not run.is_dir():
                failed.append(f"{case}: explain output directory is missing: {run}")
                continue
            required = {
                "map.json",
                "board.json",
                "video.mp4",
                "page.html",
                "infographic.png",
                "comment.md",
                "run.json",
            }
            missing = {name for name in required if not (run / name).is_file()}
            if missing:
                failed.append(f"{case}: required outputs missing: {sorted(missing)}")
                continue
            rendered = True
        finally:
            if had_output and not rendered:
                if out.exists():
                    shutil.rmtree(out)
                shutil.move(backup, out)
        result["out"] = str(run)
        (folder / "cli.json").write_text(json.dumps(result) + "\n")
        heard = subprocess.run([str(args.prc), "listen", str(run)], capture_output=True, text=True)
        (folder / "listen.log").write_text(heard.stdout + heard.stderr)
        if heard.returncode != 0:
            failed.append(f"{case}: listen exited {heard.returncode}")
        identity |= {
            "prc_commit": args.commit,
            "proof": str(args.wheel.parent.parent),
            "wheel": str(args.wheel),
            "wheel_sha256": wheel_hash,
            "prc_binary_sha256": binary_hash,
            "command": command,
            "started_at": started,
            "completed_at": datetime.now(UTC).isoformat(),
            "out": str(run),
        }
        previous = set(identity.get("output_hashes", {}))
        names = {name for name in previous if (run / name).is_file()}
        names.update(
            name
            for name in (
                "map.json",
                "board.json",
                "video.mp4",
                "page.html",
                "comment.md",
                "run.json",
                "infographic.png",
                "infographic/brief.json",
                "infographic/check.json",
                "listening.json",
            )
            if (run / name).is_file()
        )
        identity["output_hashes"] = {
            name: hashlib.sha256((run / name).read_bytes()).hexdigest() for name in sorted(names)
        }
        identity.pop("audio_checks", None)
        identity_path.write_text(json.dumps(identity, indent=1) + "\n")
        print(case, "rendered", run, "listen", heard.returncode)
    for line in failed:
        print(line, file=sys.stderr)
    return 1 if failed else 0


def without_infographics(command: list[str]) -> list[str]:
    kept: list[str] = []
    skip = False
    for part in command:
        if skip:
            skip = False
        elif part == "--infographic":
            skip = True
        elif not part.startswith("--infographic="):
            kept.append(part)
    return kept


if __name__ == "__main__":
    sys.exit(main())
