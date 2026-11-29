from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "rebuild_acceptance.py"
EXPECTED_OUTPUTS = (
    "map.json",
    "board.json",
    "page.html",
    "video.mp4",
    "infographic.png",
    "comment.md",
    "run.json",
)


@pytest.mark.parametrize("missing", [None, "page.html", "video.mp4", "infographic.png"])
def test_rebuild_records_current_outputs_with_relative_cli_and_wheel(
    tmp_path: Path, missing: str | None
) -> None:
    case = tmp_path / "acceptance" / "demo"
    case.mkdir(parents=True)
    work = tmp_path / "work"
    work.mkdir()
    out = case / "output"
    out.mkdir()
    (out / "map.html").write_text("previous render")
    old = {
        "cwd": str(work),
        "out": str(out),
        "command": ["old-prc", "explain", "--out", str(out)],
        "output_hashes": {"map.html": "stale", "infographic.png": "obsolete"},
        "proof": "old-proof",
        "completed_at": "2000-01-01T00:00:00+00:00",
    }
    (case / "render-identity.json").write_text(json.dumps(old))
    prc = tmp_path / "fake-prc"
    prc.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "from pathlib import Path\n"
        "if sys.argv[1] == 'explain':\n"
        "    out = Path(sys.argv[sys.argv.index('--out') + 1])\n"
        "    out.mkdir(parents=True)\n"
        "    for name in ['map.json','board.json','page.html','video.mp4','infographic.png','comment.md','run.json']:\n"
        f"        if name != {missing!r}: (out / name).write_text('current output')\n"
        "    print(json.dumps({'out': str(out)}))\n"
        "else:\n"
        "    (Path(sys.argv[2]) / 'listening.json').write_text('{\"passed\": true}')\n"
    )
    prc.chmod(0o755)
    wheel = tmp_path / "proof" / "dist" / "test.whl"
    wheel.parent.mkdir(parents=True)
    wheel.write_bytes(b"wheel")
    done = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/rebuild_acceptance.py"),
            "acceptance",
            "--prc",
            "fake-prc",
            "--wheel",
            "proof/dist/test.whl",
            "--commit",
            "current-commit",
            "--before",
            "previous",
            "demo",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    if missing:
        assert done.returncode != 0
        assert missing in done.stderr
        return
    assert done.returncode == 0, done.stderr
    identity = json.loads((case / "render-identity.json").read_text())
    assert identity["command"][0] == str(prc)
    assert identity["wheel"] == str(wheel)
    assert identity["proof"] == str(wheel.parent.parent)
    assert identity["completed_at"] > identity["started_at"]
    assert identity["prc_commit"] == "current-commit"
    assert "map.html" not in identity["output_hashes"]
    assert "card.png" not in identity["output_hashes"]
    for name in ("page.html", "listening.json", "video.mp4", "infographic.png"):
        assert (
            identity["output_hashes"][name] == hashlib.sha256((out / name).read_bytes()).hexdigest()
        )
    assert (case.parent / "before-previous/demo/output/map.html").read_text() == "previous render"


@pytest.mark.parametrize(
    "mode", ["missing-candidates", "failed-render", "incomplete-output", "success"]
)
def test_rebuild_resolves_and_preserves_previous_output(tmp_path: Path, mode: str) -> None:
    case = tmp_path / "acceptance" / "case"
    case.mkdir(parents=True)
    cwd = tmp_path / "recorded-cwd"
    out = cwd / "output"
    out.mkdir(parents=True)
    (out / "map.json").write_text("previous")
    identity = case / "render-identity.json"
    identity.write_text(
        json.dumps(
            {
                "cwd": str(cwd),
                "out": "output",
                "command": ["original-prc", "explain"],
                "output_hashes": {"map.json": "old"},
            }
        )
    )
    old_identity = identity.read_bytes()
    (case / "cli.json").write_text("previous")
    wheel = tmp_path / "prc.whl"
    wheel.write_bytes(b"wheel fixture")
    binary = tmp_path / "prc"
    binary.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "from pathlib import Path\n"
        "if sys.argv[1] == 'explain':\n"
        "    out = Path('output')\n"
        "    out.mkdir(exist_ok=True)\n"
        f"    for name in {EXPECTED_OUTPUTS!r}:\n"
        f"        if not ({mode == 'incomplete-output'} and name == 'page.html'):\n"
        "            (out / name).write_text('new')\n"
        f"    sys.exit(2) if {mode == 'failed-render'} else None\n"
        '    print(\'{"out": "output"}\')\n'
    )
    binary.chmod(0o755)
    args = [
        sys.executable,
        str(SCRIPT),
        str(case.parent),
        "--prc",
        str(binary),
        "--wheel",
        str(wheel),
        "--commit",
        "fixture",
        "--before",
        "test",
        "case",
    ]
    if mode == "missing-candidates":
        args += ["--candidates", str(tmp_path / "empty")]
    result = subprocess.run(args, cwd=tmp_path, capture_output=True, text=True)
    backup = case.parent / "before-test" / "case"
    if mode == "success":
        assert result.returncode == 0, result.stderr
        assert (backup / "output" / "map.json").read_text() == "previous"
        assert (out / "map.json").read_text() == "new"
        updated = json.loads(identity.read_bytes())
        assert updated["out"] == str(out)
        assert json.loads((case / "cli.json").read_text()) == {"out": str(out)}
        assert updated["prc_binary_sha256"] == hashlib.sha256(binary.read_bytes()).hexdigest()
    else:
        assert result.returncode == 1, result.stderr
        assert (out / "map.json").read_text() == "previous"
        assert identity.read_bytes() == old_identity
        assert (case / "cli.json").read_text() == "previous"


def test_rebuild_replaces_both_infographic_flag_forms(tmp_path: Path) -> None:
    case = tmp_path / "demo"
    case.mkdir()
    identity = case / "render-identity.json"
    identity.write_text(
        json.dumps(
            {
                "cwd": str(case),
                "out": "output",
                "command": [
                    "old-prc",
                    "explain",
                    "--infographic=old.png",
                    "--out",
                    "output",
                    "--infographic",
                    "also-old.png",
                ],
            }
        )
    )
    candidates = tmp_path / "candidates"
    drawn = candidates / case.name
    drawn.mkdir(parents=True)
    for name in ("candidate-02.png", "candidate-01.png"):
        (drawn / name).write_bytes(b"fixture")
    binary = tmp_path / "prc"
    binary.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "from pathlib import Path\n"
        "if sys.argv[1] == 'explain':\n"
        "    Path('output').mkdir()\n"
        f"    for name in {EXPECTED_OUTPUTS!r}: (Path('output') / name).touch()\n"
        "    (Path('output') / 'argv').write_text('\\n'.join(sys.argv[1:]))\n"
        '    print(\'{"out": "output"}\')\n'
    )
    binary.chmod(0o755)
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            str(tmp_path),
            "--prc",
            str(binary),
            "--wheel",
            str(binary),
            "--commit",
            "fixture",
            "--before",
            "test",
            "--candidates",
            str(candidates),
            case.name,
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert (case / "output" / "argv").read_text().splitlines() == [
        "explain",
        "--out",
        "output",
        "--infographic",
        str(drawn / "candidate-01.png"),
        "--infographic",
        str(drawn / "candidate-02.png"),
    ]
