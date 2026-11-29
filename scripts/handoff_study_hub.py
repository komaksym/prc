#!/usr/bin/env python3
"""Supervised handoff for the paired session hub.

Start or reuse one supervised hub process for a given study directory,
detached from the agent session so it survives after the turn ends
(detached via start_new_session, which calls setsid; equivalent to a
background nohup pidfile launch). Wait until the exact printed URL answers
from the host. Load that exact URL in real Chromium and require the hub to
render. Drive one read-only interaction (Prepare next reading -> preview)
that must not mutate the study. Hold a silent preconnect socket open during
the check and require the hub to keep answering afterwards. Write a handoff
record under artifacts/handoff/ with url, port, pid, pidfile, screenshot,
and each check result. Refuse to print a URL when any check fails:
on failure this script exits nonzero with HANDOFF REFUSED on stderr and
prints no URL to stdout.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import errno
import fcntl
import hashlib
import json
import os
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RECORD_DIR = ROOT / "artifacts" / "handoff"
DEFAULT_PIDFILE = DEFAULT_RECORD_DIR / "study-hub.pid"
DEFAULT_BROWSER_CACHE = ROOT / "artifacts" / "release" / "browser-cache"
FORBIDDEN_SUBSTR = "paired-study/private"
PREPARE_LABEL = "Prepare next reading"


class ProcessIdentityTimeout(Exception):
    pass


class ProcessIdentityUnavailable(Exception):
    pass


def _pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _die(message: str, code: int = 1) -> None:
    print(f"handoff_study_hub: {message}", file=sys.stderr, flush=True)
    raise SystemExit(code)


def _refuse(message: str) -> None:
    # Never print a URL on this path. Stdout stays empty so a caller
    # cannot copy a dead hub address. Details go to stderr only.
    print(f"HANDOFF REFUSED: {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _kernel_identity(pid: int) -> str | None:
    """Identify a live detached session leader independently of its displayed argv."""
    if pid <= 1:
        return None
    try:
        if sys.platform == "darwin":
            # proc_bsdinfo in <sys/proc_info.h>; pbi_status is SZOMB (5) for zombies.
            layout = struct.Struct("=4xI92xI16xQQ")
            buf = ctypes.create_string_buffer(layout.size)
            proc_pidinfo = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True).proc_pidinfo
            proc_pidinfo.argtypes = [
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_uint64,
                ctypes.c_void_p,
                ctypes.c_int,
            ]
            size = proc_pidinfo(pid, 3, 0, buf, len(buf))  # PROC_PIDTBSDINFO
            # libproc can exclude an exited child before its parent reaps it.
            if size == 0 and ctypes.get_errno() == errno.ESRCH:
                return None
            if size != layout.size:
                raise ProcessIdentityUnavailable(f"cannot read kernel identity for pid {pid}")
            status, group, seconds, microseconds = layout.unpack(buf)
            if status == 5 or group != pid or os.getsid(pid) != pid:
                return None
            return f"darwin:{seconds}:{microseconds}"
        if sys.platform == "linux":
            # /proc/<pid>/stat fields 3 onwards. comm can contain spaces and ')'.
            fields = Path(f"/proc/{pid}/stat").read_text(errors="replace").rsplit(")", 1)[1].split()
            if fields[0] in {"Z", "X", "x"} or int(fields[3]) != pid:
                return None
            boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
            return f"linux:{boot}:{int(fields[19])}"
    except ProcessLookupError:
        return None
    except FileNotFoundError as err:
        if sys.platform == "linux" and err.filename == f"/proc/{pid}/stat" and not _pid_exists(pid):
            return None
        raise ProcessIdentityUnavailable(f"cannot read kernel identity for pid {pid}") from err
    except (OSError, ValueError, IndexError) as err:
        raise ProcessIdentityUnavailable(f"cannot read kernel identity for pid {pid}") from err
    raise ProcessIdentityUnavailable(f"kernel identity is unsupported on {sys.platform}")


def _process_start(pid: int, command: list[str]) -> str | None:
    if pid <= 1:
        return None
    try:
        result = subprocess.run(
            ["ps", "-ww", "-p", str(pid), "-o", "stat=", "-o", "lstart=", "-o", "command="],
            capture_output=True,
            text=True,
            env={**os.environ, "LC_ALL": "C"},
            timeout=1.0,
        )
    except subprocess.TimeoutExpired as err:
        raise ProcessIdentityTimeout from err
    except OSError as err:
        raise ProcessIdentityUnavailable(f"cannot query legacy command for pid {pid}") from err
    fields = result.stdout.strip().split(maxsplit=6)
    if fields and fields[0].startswith("Z"):
        return None
    if result.returncode or len(fields) != 7 or fields[6].startswith(("(", "[")):
        if not _pid_exists(pid):
            return None
        raise ProcessIdentityUnavailable(f"cannot read legacy command for live pid {pid}")
    args = " " + " ".join(command[1:])
    if not fields[6].endswith(args):
        return None
    executable = fields[6].removesuffix(args)
    if executable != command[0]:
        # macOS can display the resolved image instead of the invoked alias.
        if not Path(executable).is_absolute():
            return None
        try:
            if not os.path.samefile(executable, command[0]):
                return None
        except OSError:
            return None
    return " ".join(fields[1:6])


def _recorded_process_start(data: dict[str, Any]) -> str | None:
    pid, port = data.get("pid"), data.get("port")
    study = data.get("study")
    executable = data.get("executable", sys.executable)
    if (
        type(pid) is not int
        or type(port) is not int
        or not 0 < port <= 65535
        or not isinstance(study, str)
        or not isinstance(executable, str)
    ):
        return None
    command = [executable, "-m", "prc.cli", "eval-session", study, "--port", str(port)]
    return _process_start(pid, command)


def _matches_process(data: dict[str, Any]) -> bool:
    if "identity" in data:
        pid, identity = data.get("pid"), data["identity"]
        port, study = data.get("port"), data.get("study")
        return (
            type(pid) is int
            and type(port) is int
            and 0 < port <= 65535
            and isinstance(study, str)
            and isinstance(identity, str)
            and _kernel_identity(pid) == identity
        )
    started = data.get("started")
    return isinstance(started, str) and _recorded_process_start(data) == started


def _discard_unverified_pidfile(pidfile: Path, data: dict[str, Any]) -> None:
    if "identity" not in data and "started" not in data:
        pid = data.get("pid")
        pid_only = "study" not in data or "port" not in data
        if _recorded_process_start(data) is not None or (
            pid_only and type(pid) is int and pid > 1 and _pid_exists(pid)
        ):
            _die(
                f"legacy pidfile {pidfile} lacks an identity; stop its hub from the original supervisor"
            )
    pidfile.unlink(missing_ok=True)


def _read_pidfile(path: Path) -> dict[str, Any] | None:
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not raw:
        return None
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and "pid" in data:
            return data
    except ValueError:
        pass
    try:
        return {"pid": int(raw.split()[0])}
    except ValueError:
        return None


def _write_pidfile(path: Path, payload: dict[str, Any]) -> None:
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp = Path(handle.name)
            json.dump(payload, handle, indent=2)
            handle.write("\n")
        tmp.replace(path)
        tmp = None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def _reap_child(proc: subprocess.Popen[bytes]) -> None:
    # This Popen owns the child directly. No pidfile is needed to signal it.
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def _http_get(url: str, timeout: float = 5.0) -> tuple[int, bytes]:
    req = urllib.request.Request(url)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as err:
        try:
            body = err.read()
        except Exception:
            body = b""
        return int(err.code), body


def _wait_for_url(url: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            status, _ = _http_get(url, timeout=3.0)
            if status == 200:
                return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


def _session_hash(study: Path) -> str:
    data = (study / "session.json").read_bytes()
    return hashlib.sha256(data).hexdigest()


def _stop_pidfile(pidfile: Path, *, quiet: bool = False) -> int:
    data = _read_pidfile(pidfile)
    if not data:
        print(f"no supervised hub at {pidfile}", flush=True)
        return 0
    pid = data["pid"]
    if not _matches_process(data):
        _discard_unverified_pidfile(pidfile, data)
        if not quiet:
            print(f"hub pid {pid} could not be verified; cleared {pidfile}", flush=True)
        return 0
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    except OSError as err:
        _die(f"cannot signal pid {pid}: {err}")
    for _ in range(20):
        if not _matches_process(data):
            break
        time.sleep(0.25)
    else:
        _die(f"supervised hub pid {pid} did not stop; retained {pidfile}")
    pidfile.unlink(missing_ok=True)
    if not quiet:
        print(f"stopped supervised hub pid {pid}; cleared {pidfile}", flush=True)
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Supervise one study hub, prove the exact URL in Chromium, record the handoff."
    )
    parser.add_argument(
        "study", type=Path, help="study directory to serve (a copy, never the sealed original)"
    )
    parser.add_argument("--port", type=int, default=0, help="loopback port; 0 picks a free port")
    parser.add_argument("--pidfile", type=Path, default=DEFAULT_PIDFILE)
    parser.add_argument("--record-dir", type=Path, default=DEFAULT_RECORD_DIR)
    parser.add_argument(
        "--timeout", type=float, default=20.0, help="seconds to wait for the URL to answer"
    )
    parser.add_argument(
        "--stop", action="store_true", help="stop the supervised hub named by --pidfile"
    )
    return parser


def main() -> int:
    args = _build_parser().parse_args()
    pidfile = Path(args.pidfile)
    if not pidfile.is_absolute():
        pidfile = ROOT / pidfile
    pidfile = pidfile.resolve()
    record_dir = Path(args.record_dir)
    if not record_dir.is_absolute():
        record_dir = (ROOT / record_dir).resolve()
    record_dir.mkdir(parents=True, exist_ok=True)

    pidfile.parent.mkdir(parents=True, exist_ok=True)
    # Keep the lock inode in place across pidfile replacements and removals.
    with pidfile.with_name(pidfile.name + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            mode = pidfile.lstat().st_mode
        except FileNotFoundError:
            pass
        except OSError as err:
            _refuse(f"cannot inspect supervisor pidfile {pidfile}: {err}")
        else:
            if not stat.S_ISREG(mode):
                _refuse(f"supervisor pidfile {pidfile} must be a regular file")
        try:
            if args.stop:
                return _stop_pidfile(pidfile)
            return _handoff(args, pidfile, record_dir)
        except ProcessIdentityTimeout:
            # A failed identity probe gives no evidence that the hub exited.
            _refuse(f"ps timed out while checking {pidfile}; retry the command")
        except ProcessIdentityUnavailable as err:
            _refuse(f"{err} while checking {pidfile}; retry the command")


def _handoff(args: argparse.Namespace, pidfile: Path, record_dir: Path) -> int:

    study = Path(args.study).resolve()
    if FORBIDDEN_SUBSTR in str(study):
        _die(
            f"refusing sealed original under {FORBIDDEN_SUBSTR}; "
            "copy the study outside artifacts/paired-study/private first "
            "(the live operator server must stay untouched)"
        )
    if not study.is_dir():
        _die(f"study directory is missing: {study}")
    for name in ("study.json", "session.json"):
        if not (study / name).is_file():
            _die(f"study directory lacks {name}: {study}")

    # Take the baseline before starting or contacting the server. The browser
    # can sweep an expired trial when it loads the study state.
    try:
        before_hash = _session_hash(study)
    except OSError as err:
        _refuse(f"cannot read session.json: {err}")

    # Reuse one supervised hub process for this study directory.
    pid: int | None = None
    port: int = int(args.port)
    url: str | None = None
    log_path: Path | None = None
    stored = _read_pidfile(pidfile)
    if stored is not None and _matches_process(stored):
        old_pid = stored["pid"]
        old_study = stored.get("study")
        old_port = stored["port"]
        old_url = f"http://127.0.0.1:{old_port}"
        if old_study == str(study):
            if _wait_for_url(old_url, timeout=5.0) and _matches_process(stored):
                pid, url = old_pid, old_url
                port = old_port
                log_text = stored.get("log")
                log_path = Path(log_text) if log_text else record_dir / f"server-{port}.log"
                print(f"reusing supervised hub pid {pid} at {url}", file=sys.stderr, flush=True)
            else:
                print(
                    "stale pidfile (process alive but URL silent); restarting",
                    file=sys.stderr,
                    flush=True,
                )
                _stop_pidfile(pidfile, quiet=True)
        else:
            _die(
                f"pidfile {pidfile} already supervises pid {old_pid} for {old_study}; "
                f"refusing to replace it for {study} (use --stop or another --pidfile)"
            )
    elif stored is not None:
        _discard_unverified_pidfile(pidfile, stored)

    if url is None:
        if port == 0:
            port = _pick_free_port()
        else:
            # Refuse to shadow a live listener on the requested port.
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.settimeout(1.0)
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    _die(f"port {port} already answers; pass --port 0 or stop its owner first")
        url = f"http://127.0.0.1:{port}"
        log_path = record_dir / f"server-{port}.log"
        env = dict(os.environ)
        src = str(ROOT / "src")
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = src if not existing else src + os.pathsep + existing
        if not env.get("PLAYWRIGHT_BROWSERS_PATH") and DEFAULT_BROWSER_CACHE.is_dir():
            env["PLAYWRIGHT_BROWSERS_PATH"] = str(DEFAULT_BROWSER_CACHE)
        cmd = [sys.executable, "-m", "prc.cli", "eval-session", str(study), "--port", str(port)]
        # start_new_session detaches (setsid) so the hub survives the agent turn;
        # this is the background nohup equivalent with a pidfile for later --stop.
        with open(log_path, "ab", buffering=0) as log_handle:
            proc = subprocess.Popen(
                cmd,
                cwd=str(ROOT),
                stdin=subprocess.DEVNULL,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                env=env,
            )
        pid = int(proc.pid)
        registered = ready = False
        try:
            # Popen launched the exact command in its own session. Poll again after
            # sampling to ensure this is still our child before recording identity.
            identity = _kernel_identity(pid)
            if identity is None or proc.poll() is not None:
                _refuse(f"cannot record supervised hub identity for pid {pid}")
            _write_pidfile(
                pidfile,
                {
                    "pid": pid,
                    "port": port,
                    "url": url,
                    "study": str(study),
                    "log": str(log_path),
                    "identity": identity,
                },
            )
            registered = True
            print(
                f"started supervised hub pid {pid} at {url} (log {log_path})",
                file=sys.stderr,
                flush=True,
            )
            ready = _wait_for_url(url, timeout=float(args.timeout)) and proc.poll() is None
        except OSError as err:
            _refuse(f"cannot supervise hub pid {pid} at {pidfile}: {err}")
        finally:
            if not ready:
                _reap_child(proc)
                if registered:
                    pidfile.unlink(missing_ok=True)
        if not ready:
            tail = ""
            with contextlib.suppress(OSError):
                tail = log_path.read_bytes()[-2000:].decode(errors="replace")
            _refuse(f"supervised hub pid {pid} never answered at {url}. Log tail: {tail[-500:]}")

    assert pid is not None and url is not None and log_path is not None
    checks: dict[str, dict[str, Any]] = {}
    page_errors: list[str] = []

    def _check(name: str, passed: bool, detail: str) -> None:
        checks[name] = {"pass": bool(passed), "detail": detail[:500]}

    _check("study_snapshot", True, f"session.json sha256 {before_hash[:16]}")

    # The HTML route confirms readiness without sweeping trial deadlines.
    try:
        status, _ = _http_get(url, timeout=5.0)
        _check("server_answers", status == 200, f"GET / -> {status}")
    except Exception as err:
        _check("server_answers", False, f"{type(err).__name__}: {err}")

    # Hold a silent preconnect socket open during the check. This is the exact
    # past failure: a browser-style connection that sends nothing once blocked
    # the single-threaded hub forever. The hub must keep answering afterwards.
    host, _, port_text = url.removeprefix("http://").partition(":")
    silent = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    silent_open = False
    try:
        silent.settimeout(5.0)
        silent.connect((host, int(port_text)))
        silent.settimeout(None)
        silent_open = True
        _check(
            "silent_preconnect_held",
            True,
            "silent socket connected and held open with no bytes sent",
        )
    except OSError as err:
        _check("silent_preconnect_held", False, f"cannot open silent socket: {err}")

    screenshot_path: Path | None = None
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    preview_ok = False
    try:
        if not silent_open:
            raise RuntimeError(
                "silent preconnect failed; refusing to hand off without the block check"
            )
        from playwright.sync_api import sync_playwright

        if not os.environ.get("PLAYWRIGHT_BROWSERS_PATH") and DEFAULT_BROWSER_CACHE.is_dir():
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(DEFAULT_BROWSER_CACHE)
        screenshot_path = record_dir / f"handoff-{stamp}.png"
        with sync_playwright() as driver:
            try:
                browser = driver.chromium.launch(headless=True)
            except Exception:
                browser = driver.chromium.launch(headless=True, args=["--no-sandbox"])
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                # Load the exact URL that will be handed off, not a fixture copy.
                page.goto(url, timeout=15000)
                page.get_by_role("button", name=PREPARE_LABEL).wait_for(timeout=10000)
                _check("hub_renders", True, "exact URL renders with Prepare next reading visible")
                # Safe read-only interaction: Prepare shows the preview panel.
                # It must not start a trial or mutate the study (no Start click).
                page.get_by_role("button", name=PREPARE_LABEL).click()
                page.locator("#preview").wait_for(state="visible", timeout=10000)
                title_text = page.locator("#previewtitle").inner_text().strip()
                if title_text:
                    preview_ok = True
                    _check("preview_appears", True, "preview visible")
                else:
                    _check("preview_appears", False, "preview panel visible but title is empty")
                page.screenshot(path=str(screenshot_path))
                _check("screenshot_saved", screenshot_path.is_file(), str(screenshot_path))
            finally:
                browser.close()
    except Exception as err:
        if screenshot_path is None:
            screenshot_path = record_dir / f"handoff-{stamp}.png"
        _check(
            "hub_renders",
            checks.get("hub_renders", {}).get("pass", False),
            checks.get("hub_renders", {}).get("detail", f"{type(err).__name__}: {err}"),
        )
        if "preview_appears" not in checks:
            _check("preview_appears", False, f"{type(err).__name__}: {err}")
        if "screenshot_saved" not in checks:
            _check("screenshot_saved", False, f"{type(err).__name__}: {err}")
    finally:
        # Require the hub to keep answering while the silent socket stays open.
        try:
            started = time.monotonic()
            status, _ = _http_get(url, timeout=5.0)
            elapsed = time.monotonic() - started
            if status == 200 and elapsed < 5.0:
                _check(
                    "silent_preconnect_survives",
                    True,
                    f"hub answered in {elapsed:.2f}s while silent socket held",
                )
            else:
                _check(
                    "silent_preconnect_survives",
                    False,
                    f"hub slow or bad while silent held: {status} in {elapsed:.2f}s",
                )
        except Exception as err:
            _check(
                "silent_preconnect_survives",
                False,
                f"{type(err).__name__}: {err} (silent connection blocked the hub)",
            )
        with contextlib.suppress(OSError):
            silent.close()

    _check(
        "no_page_errors",
        len(page_errors) == 0,
        "no page errors" if not page_errors else "; ".join(page_errors)[:400],
    )
    try:
        after_hash = _session_hash(study)
        _check(
            "read_only",
            after_hash == before_hash,
            f"session.json unchanged {after_hash[:16]}"
            if after_hash == before_hash
            else "session.json MUTATED by the handoff check",
        )
    except OSError as err:
        _check("read_only", False, f"cannot re-read session.json: {err}")

    passed = all(item["pass"] for item in checks.values()) and preview_ok
    if screenshot_path is None:
        screenshot_path = record_dir / f"handoff-{stamp}.png"
    record_path = screenshot_path.with_suffix(".json")
    record = {
        "url": url,
        "port": port,
        "pid": pid,
        "pidfile": str(pidfile),
        "study": str(study),
        "screenshot": str(screenshot_path),
        "log": str(log_path),
        "preview": {"visible": preview_ok},
        "page_errors": page_errors,
        "checks": checks,
        "passed": passed,
        "created_at": datetime.now(UTC).isoformat(),
    }
    record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")

    if not passed:
        failed = sorted(name for name, item in checks.items() if not item["pass"])
        _refuse(
            f"checks failed ({', '.join(failed)}); record kept at {record_path}, no URL printed"
        )

    # Success path only: print the exact handed-off URL to stdout.
    print(url, flush=True)
    print(f"handoff record: {record_path}", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
