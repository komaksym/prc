from __future__ import annotations

import json
import runpy
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "handoff_study_hub.py"


@pytest.mark.parametrize("mismatch", [None, "executable", "study", "port", "zombie"], ids=str)
def test_process_start_checks_ps_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mismatch: str | None
) -> None:
    handoff = runpy.run_path(str(SCRIPT))
    real = tmp_path / "real python"
    real.touch()
    alias = tmp_path / "alias python"
    alias.symlink_to(real)
    other = tmp_path / "other python"
    other.touch()
    command = [str(alias), "-m", "prc.cli", "eval-session", "/tmp/my study", "--port", "9234"]
    observed = command.copy()
    observed[0] = str(other if mismatch == "executable" else real)
    if mismatch == "study":
        observed[-3] = "/tmp/wrong study"
    if mismatch == "port":
        observed[-1] = "9235"
    status = "Z+" if mismatch == "zombie" else "S+"
    started = "Sat Nov 28 20:30:00 2026"

    def ps(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        env = kwargs.get("env")
        assert isinstance(env, dict) and env["LC_ALL"] == "C"
        return subprocess.CompletedProcess(args, 0, f"{status}   {started} {' '.join(observed)}\n")

    monkeypatch.setattr(subprocess, "run", ps)
    assert handoff["_process_start"](42, command) == (started if mismatch is None else None)


def test_spawn_identity_retries_unavailable_ps(monkeypatch: pytest.MonkeyPatch) -> None:
    handoff = runpy.run_path(str(SCRIPT))
    wait_for_identity = handoff["_wait_for_process_start"]
    command = [sys.executable, "-c", "import time; time.sleep(30)"]
    started = "Sat Nov 28 20:30:00 2026"
    with subprocess.Popen(command) as child:
        try:
            attempts = iter([None, started])
            monkeypatch.setitem(
                wait_for_identity.__globals__, "_process_start", lambda *_: next(attempts)
            )
            assert wait_for_identity(child, command) == started
        finally:
            child.terminate()


@pytest.mark.parametrize("expired", [False, True], ids=["unchanged", "deadline"])
def test_handoff_detects_deadline_mutation(tmp_path: Path, expired: bool) -> None:
    from paired_builder import build_manifest
    from prc.evaluation import kit, session

    study = tmp_path / "study"
    kit.prepare_study(build_manifest(tmp_path / "fixture", pairs=2).manifest, study)
    state_path = study / "session.json"
    state = json.loads(state_path.read_text())
    trial_id = state["order"][0]
    if expired:
        started = time.time() - session.DEADLINE_SECONDS - 60
        state.update(active_trial=trial_id, started_at=started)
        state["trials"][trial_id].update(state="active", started_at=started)
        state_path.write_text(json.dumps(state))
    before = state_path.read_bytes()

    command = [
        sys.executable,
        str(SCRIPT),
        str(study),
        "--pidfile",
        str(tmp_path / "hub.pid"),
        "--record-dir",
        str(tmp_path),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
        (record_path,) = tmp_path.glob("handoff-*.json")
        record = json.loads(record_path.read_text())
        assert record["checks"]["preview_appears"]["pass"], record
        assert record["checks"]["screenshot_saved"]["pass"], record
        if expired:
            after = json.loads(state_path.read_text())
            assert after["active_trial"] is None
            assert after["trials"][trial_id]["state"] == "timed_out"
            assert result.returncode == 1, result.stderr
            assert result.stdout == ""
            assert not record["checks"]["read_only"]["pass"]
        else:
            assert result.returncode == 0, result.stderr
            assert result.stdout.strip() == record["url"]
            assert state_path.read_bytes() == before
            assert record["checks"]["read_only"]["pass"]
    finally:
        subprocess.run([*command, "--stop"], check=True, capture_output=True, timeout=10)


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
            started = handoff["_wait_for_process_start"](child, command)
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
