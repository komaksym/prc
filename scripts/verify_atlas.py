import json
import subprocess
import sys
from pathlib import Path


def verify(source: Path, out: Path) -> None:
    from playwright.sync_api import sync_playwright

    subprocess.run(
        [
            sys.executable,
            "-m",
            "prc.explainer.atlas",
            "eval/vllm-71659.json",
            "--map",
            str(next(source.glob("acquire/*/map.json"))),
            "--git-dir",
            str(next(source.glob("store/git-cache/*71659.git"))),
            "--out",
            str(out),
        ],
        check=True,
    )
    subprocess.run(
        [sys.executable, "scripts/verify_video_audio.py", str(out / "video.mp4")], check=True
    )
    assert (out / "infographic.png").read_bytes().startswith(b"\x89PNG")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(offline=True)
        page.goto((out / "page.html").resolve().as_uri())
        assert not page.locator("video,audio,script,iframe").count()
        for width in [390, 1280]:
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            for item in page.locator("summary").all():
                item.click()
                assert item.locator("..").locator("pre").first.is_visible()
            assert page.locator("details[open]").count() == 6
            board = json.loads(Path("eval/vllm-71659.json").read_text())
            expected = [
                f"https://github.com/vllm-project/vllm/blob/{board['head']}/{path}#L{start}-L{end}"
                for part in board["parts"]
                for path, start, end, _ in part["refs"]
            ]
            assert [a.get_attribute("href") for a in page.locator("details a").all()] == expected
            assert "Qwen4ExpForConditionalGeneration" in page.locator("article").inner_text()
            page.screenshot(path=out / f"article-{width}.png", full_page=True)
            page.reload()
        browser.close()


if __name__ == "__main__":
    verify(Path(sys.argv[1]), Path(sys.argv[2]))
