from __future__ import annotations

import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "handoff_study_hub.py"


def test_stop_ignores_unrelated_process(tmp_path: Path) -> None:
    pidfile = tmp_path / "hub.pid"
    with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"]) as child:
        try:
            pidfile.write_text(
                json.dumps(
                    {
                        "pid": child.pid,
                        "study": str(tmp_path),
                        "port": 9234,
                    }
                )
            )
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    str(tmp_path),
                    "--pidfile",
                    str(pidfile),
                    "--record-dir",
                    str(tmp_path),
                    "--stop",
                ],
                capture_output=True,
                text=True,
            )
            assert result.returncode == 0, result.stderr
            assert child.poll() is None
            assert not pidfile.exists()
        finally:
            if child.poll() is None:
                child.terminate()


def test_restart_stops_unresponsive_owned_hub_before_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from paired_builder import build_manifest
    from prc.evaluation import kit

    handoff = runpy.run_path(str(SCRIPT))
    main = handoff["main"]
    pidfile = tmp_path / "hub.pid"
    study = tmp_path / "study"
    kit.prepare_study(build_manifest(tmp_path / "fixture", pairs=2).manifest, study)
    port = handoff["_pick_free_port"]()
    command = [sys.executable, "-m", "prc.cli", "eval-session", str(study), "--port", str(port)]
    with subprocess.Popen(command, cwd=ROOT, stdout=subprocess.DEVNULL) as child:
        try:
            started = handoff["_process_start"](child.pid, " ".join(command))
            assert started
            legacy = {"pid": child.pid, "port": port, "study": str(study)}
            pidfile.write_text(json.dumps(legacy))
            with pytest.raises(SystemExit):
                handoff["_stop_pidfile"](pidfile)
            assert child.poll() is None
            assert pidfile.exists()
            pidfile.write_text(json.dumps(dict(legacy, executable=sys.executable, started=started)))
            monkeypatch.setitem(main.__globals__, "_wait_for_url", lambda *_a, **_kw: False)

            def replacement_port() -> None:
                assert child.wait(timeout=1) == -15
                assert not pidfile.exists()
                raise SystemExit("replacement reached")

            monkeypatch.setitem(main.__globals__, "_pick_free_port", replacement_port)
            monkeypatch.setattr(
                sys,
                "argv",
                [
                    str(SCRIPT),
                    str(study),
                    "--pidfile",
                    str(pidfile),
                    "--record-dir",
                    str(tmp_path),
                ],
            )
            with pytest.raises(SystemExit, match="replacement reached"):
                main()
        finally:
            if child.poll() is None:
                child.terminate()
