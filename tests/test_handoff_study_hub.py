from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "handoff_study_hub.py"


@pytest.mark.parametrize("failure", ["directory", "write", "rename"])
def test_failed_pidfile_registration_leaves_no_hub(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failure: str,
) -> None:
    from paired_builder import build_manifest
    from prc.evaluation import kit

    handoff = runpy.run_path(str(SCRIPT))
    study = tmp_path / "study"
    kit.prepare_study(build_manifest(tmp_path / "fixture", pairs=2).manifest, study)
    pidfile = tmp_path / "hub.pid"
    if failure == "directory":
        pidfile.mkdir()

    def fail(*args: object, **kwargs: object) -> None:
        raise OSError(f"injected pidfile {failure} failure")

    if failure == "write":
        monkeypatch.setattr(handoff["json"], "dump", fail)
        monkeypatch.setattr(Path, "write_text", fail)
    elif failure == "rename":
        monkeypatch.setattr(Path, "replace", fail)

    children = []
    popen = subprocess.Popen

    def track_child(command: list[str], *args: Any, **kwargs: Any) -> subprocess.Popen[Any]:
        child: subprocess.Popen[Any] = popen(command, *args, **kwargs)
        if command[1:4] == ["-m", "prc.cli", "eval-session"]:
            children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", track_child)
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
    try:
        error = None
        try:
            handoff["main"]()
        except (OSError, SystemExit) as exc:
            error = exc
        if failure == "directory":
            assert not children
            assert pidfile.is_dir()
        else:
            assert len(children) == 1
            assert children[0].poll() is not None
            assert not pidfile.exists()
        assert not list(tmp_path.glob("*.tmp"))
        assert isinstance(error, SystemExit) and error.code == 1
        out = capsys.readouterr()
        assert not out.out
        assert "HANDOFF REFUSED" in out.err and str(pidfile) in out.err
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=5)


@pytest.mark.parametrize("operation", ["start", "stop"])
def test_ps_timeout_preserves_live_pidfile(tmp_path: Path, operation: str) -> None:
    from paired_builder import build_manifest
    from prc.evaluation import kit

    handoff = runpy.run_path(str(SCRIPT))
    study = tmp_path / "study"
    kit.prepare_study(build_manifest(tmp_path / "fixture", pairs=2).manifest, study)
    port = handoff["_pick_free_port"]()
    pidfile = tmp_path / "hub.pid"
    command = [
        sys.executable,
        str(SCRIPT),
        str(study),
        "--pidfile",
        str(pidfile),
        "--record-dir",
        str(tmp_path),
    ]
    shim = tmp_path / "ps"
    shim.write_text("#!/bin/sh\nexec /bin/sleep 5\n")
    shim.chmod(0o755)
    hub_command = [sys.executable, "-m", "prc.cli", "eval-session", str(study), "--port", str(port)]
    with subprocess.Popen(hub_command, stdout=subprocess.DEVNULL) as hub:
        try:
            started = handoff["_wait_for_process_start"](hub, hub_command)
            assert started
            original = json.dumps(
                dict(
                    pid=hub.pid,
                    port=port,
                    study=str(study),
                    executable=sys.executable,
                    started=started,
                )
            )
            pidfile.write_text(original)
            args = [*command, "--stop"] if operation == "stop" else [*command, "--port", str(port)]
            assert handoff["_wait_for_url"](f"http://127.0.0.1:{port}", 5)
            result = subprocess.run(
                args,
                env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
                capture_output=True,
                text=True,
                timeout=10,
            )
            assert pidfile.read_text() == original
            assert hub.poll() is None
            assert result.returncode != 0 and not result.stdout
            assert "retry" in result.stderr
            subprocess.run([*command, "--stop"], check=True, capture_output=True, timeout=10)
            assert hub.wait(timeout=5) == -15
            assert not pidfile.exists()
        finally:
            if hub.poll() is None:
                hub.terminate()


def test_stop_waits_for_start_cleanup(tmp_path: Path) -> None:
    from paired_builder import build_manifest
    from prc.evaluation import kit

    study = tmp_path / "study"
    kit.prepare_study(build_manifest(tmp_path / "fixture", pairs=2).manifest, study)
    pidfile = tmp_path / "hub.pid"
    release = tmp_path / "release"
    command = [str(SCRIPT), str(study), "--pidfile", str(pidfile), "--record-dir", str(tmp_path)]
    entry = """
import runpy, sys, time
from pathlib import Path
release, script, *args = sys.argv[1:]
main = runpy.run_path(script)["main"]
sys.argv = [script, *args]
def fail_readiness(*args, **kwargs):
    deadline = time.monotonic() + 10
    while not Path(release).exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    return False
main.__globals__["_wait_for_url"] = fail_readiness
raise SystemExit(main())
"""
    with subprocess.Popen(
        [sys.executable, "-c", entry, str(release), *command],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as start:
        try:
            deadline = time.monotonic() + 10
            while not pidfile.exists() and start.poll() is None and time.monotonic() < deadline:
                time.sleep(0.01)
            original = pidfile.read_bytes()
            with subprocess.Popen(
                [sys.executable, *command, "--stop"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ) as stop:
                try:
                    with pytest.raises(subprocess.TimeoutExpired):
                        stop.wait(timeout=0.75)
                    assert pidfile.read_bytes() == original
                finally:
                    release.touch()
                    stdout, stderr = stop.communicate(timeout=10)
                assert stop.returncode == 0, stderr
                assert b"no supervised hub" in stdout
            stdout, stderr = start.communicate(timeout=10)
            assert start.returncode == 1 and not stdout
            assert b"never answered" in stderr
            assert not pidfile.exists()
        finally:
            release.touch()
            subprocess.run(
                [sys.executable, *command, "--stop"],
                check=True,
                capture_output=True,
                timeout=10,
            )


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
