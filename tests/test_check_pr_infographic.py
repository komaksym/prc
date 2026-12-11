from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_pr_infographic.py"


def _load_checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_pr_infographic", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _run_cli(
    *,
    body: str | None = None,
    body_file: Path | None = None,
    repo_root: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(SCRIPT)]
    if body_file is not None:
        cmd.extend(["--body-file", str(body_file)])
    if repo_root is not None:
        cmd.extend(["--repo-root", str(repo_root)])
    env = dict(os.environ)
    if body is not None:
        env["PR_BODY"] = body
    else:
        env.pop("PR_BODY", None)
    return subprocess.run(cmd, env=env, capture_output=True, text=True)


def test_empty_and_missing_image_fail() -> None:
    for body in ("", "   \n\t ", "## Why\nAdds a CI check with no image.\n"):
        result = _run_cli(body=body)
        assert result.returncode == 1
        assert "FAIL:" in result.stderr
        assert "infographic" in result.stderr.lower()


def test_local_paths_fail() -> None:
    bodies = [
        "![local](file:///Users/koval/Desktop/diagram.png)",
        "![abs](/Users/koval/Desktop/diagram.png)",
        '<img src="file:///tmp/out.png" alt="local">',
        "![rel](docs/pr-visuals/diagram.png)",
    ]
    for body in bodies:
        result = _run_cli(body=body)
        assert result.returncode == 1, f"expected failure for {body!r}"
        assert "FAIL:" in result.stderr


def test_blob_url_without_raw_query_fails(tmp_path: Path) -> None:
    img = tmp_path / "docs" / "pr-visuals" / "card.png"
    img.parent.mkdir(parents=True)
    img.write_bytes(b"\x89PNG\r\n\x1a\nfake")

    body = "![card](https://github.com/komaksym/prc/blob/main/docs/pr-visuals/card.png)"
    result = _run_cli(body=body, repo_root=tmp_path)
    assert result.returncode == 1
    assert "raw=true" in result.stderr


def test_missing_or_empty_committed_file_fails(tmp_path: Path) -> None:
    missing_body = "![missing](https://github.com/komaksym/prc/blob/t3/feature/docs/pr-visuals/missing.png?raw=true)"
    missing = _run_cli(body=missing_body, repo_root=tmp_path)
    assert missing.returncode == 1
    assert "FAIL:" in missing.stderr

    empty_img = tmp_path / "docs" / "pr-visuals" / "empty.png"
    empty_img.parent.mkdir(parents=True)
    empty_img.write_bytes(b"")
    empty_body = "![empty](https://github.com/komaksym/prc/blob/t3/feature/docs/pr-visuals/empty.png?raw=true)"
    empty = _run_cli(body=empty_body, repo_root=tmp_path)
    assert empty.returncode == 1
    assert "FAIL:" in empty.stderr


def test_valid_committed_blob_url_with_slashed_branch_passes(tmp_path: Path) -> None:
    img = tmp_path / "docs" / "pr-visuals" / "ci-pr-infographic-check.png"
    img.parent.mkdir(parents=True)
    img.write_bytes(b"\x89PNG\r\n\x1a\nvalid-bytes")

    body = (
        "## Why\nAdd check.\n\n"
        "![CI check overview](https://github.com/komaksym/prc/blob/"
        "t3/ci-require-pr-infographic/docs/pr-visuals/ci-pr-infographic-check.png?raw=true)\n"
    )
    result = _run_cli(body=body, repo_root=tmp_path)
    assert result.returncode == 0, result.stderr
    assert "PASS:" in result.stdout


def test_raw_githubusercontent_url_passes() -> None:
    body = "![overview](https://raw.githubusercontent.com/komaksym/prc/main/docs/pr-visuals/diagram.webp)"
    result = _run_cli(body=body)
    assert result.returncode == 0, result.stderr
    assert "PASS:" in result.stdout


def test_user_attachments_url_passes() -> None:
    body = (
        "## Why\nVisual summary:\n\n"
        "![summary](https://github.com/user-attachments/assets/12345678-90ab-cdef-1234-567890abcdef)\n"
    )
    result = _run_cli(body=body)
    assert result.returncode == 0, result.stderr
    assert "PASS:" in result.stdout


def test_html_img_tag_passes(tmp_path: Path) -> None:
    img = tmp_path / "docs" / "pr-visuals" / "visual.jpg"
    img.parent.mkdir(parents=True)
    img.write_bytes(b"\xff\xd8\xff\xe0jpeg-bytes")

    body = (
        '<p><img width="800" alt="overview" '
        'src="https://github.com/komaksym/prc/blob/main/docs/pr-visuals/visual.jpg?raw=true" /></p>'
    )
    result = _run_cli(body=body, repo_root=tmp_path)
    assert result.returncode == 0, result.stderr
    assert "PASS:" in result.stdout


def test_body_file_option_reads_from_file(tmp_path: Path) -> None:
    body_file = tmp_path / "pr_body.md"
    body_file.write_text(
        "![attached](https://github.com/user-attachments/assets/abcdef01-2345-6789-abcd-ef0123456789)\n",
        encoding="utf-8",
    )
    result = _run_cli(body_file=body_file)
    assert result.returncode == 0, result.stderr


def test_script_is_executable_and_importable() -> None:
    assert os.access(SCRIPT, os.X_OK), f"{SCRIPT} must be executable"
    checker = _load_checker()
    assert hasattr(checker, "validate_pr_body")
