from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

from prc.evaluation import kit, session
from prc.evaluation.assets import study_page


def test_analysis_labels_the_documented_interval() -> None:
    assert "<th>90% interval</th>" in study_page()


def test_stale_tab_saves_and_submits_only_its_edits(make_paired: Any, tmp_path: Path) -> None:
    fixture = make_paired(pairs=1)
    kit.prepare_study(fixture.manifest, fixture.study)
    httpd, url = session.serve(fixture.study)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context()
            first = context.new_page()
            first.on("dialog", lambda dialog: dialog.accept())
            first.goto(url)
            first.locator("#prepare").click()
            first.locator("#start").click()
            first.locator("#answer-q2").wait_for()
            stale = context.new_page()
            stale.goto(url)
            stale.locator("#answer-q2").wait_for()

            first.locator("#answer-q2").fill("First tab's answer")
            first.locator("#confidence-q2").fill("70")
            first.locator("#otheraid").check()
            first.get_by_text("Saved", exact=True).wait_for()
            stale.locator("#answer-q3").fill("Second tab's answer")
            stale.locator("#note").fill("Second tab's note")
            stale.get_by_text("Saved", exact=True).wait_for()

            observer = context.new_page()
            observer.goto(url)
            assert observer.locator("#answer-q2").input_value() == "First tab's answer"
            assert observer.locator("#answer-q3").input_value() == "Second tab's answer"
            assert observer.locator("#confidence-q2").input_value() == "70"
            assert observer.locator("#otheraid").is_checked()
            assert observer.locator("#note").input_value() == "Second tab's note"

            first.locator("#answer-q2").fill("Newer answer from the first tab")
            first.get_by_text("Saved", exact=True).wait_for()
            # Submit from the stale tab while its latest edit is still waiting to autosave.
            stale.locator("#confidence-q3").fill("85")
            stale.locator("#submit").click()
            stale.locator("#prepare").wait_for()
            saved = json.loads((fixture.study / "session.json").read_text())
            trial = next(t for t in saved["trials"].values() if t["state"] == "submitted")
            assert trial["answers"]["q2"] == "Newer answer from the first tab"
            assert trial["answers"]["q3"] == "Second tab's answer"
            assert trial["confidence"] == {"q2": 70, "q3": 85}
            assert trial["cross_exposure_submit"] == {
                "saw_other_aid": True,
                "note": "Second tab's note",
            }
            stale.screenshot(path=tmp_path / "stale-tab-submitted.png")
            browser.close()
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_browser_saves_immediate_submit_and_resumes_without_reopening_artifact(
    make_paired: Any,
    tmp_path: Path,
) -> None:
    fixture = make_paired(pairs=1)
    kit.prepare_study(fixture.manifest, fixture.study)
    httpd, url = session.serve(fixture.study)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    out = Path(__file__).parents[1] / "artifacts/e2e/paired-browser"
    out.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors: list[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(url)
            page.get_by_role("button", name="Prepare next reading").click()
            page.get_by_label("I have seen this PR before").set_checked(False)
            page.get_by_role("button", name="Start timed reading").click()
            page.frame_locator("#aid").get_by_role(
                "heading", name="Frozen Lens CI fixture"
            ).wait_for(timeout=3000)
            page.route(
                "**/api/answers",
                lambda route: route.fulfill(
                    status=503,
                    content_type="application/json",
                    body='{"error":"Planted temporary save failure"}',
                ),
                times=1,
            )
            page.get_by_label("Question 2", exact=True).fill("First save fails.")
            page.get_by_role("status").filter(has_text="Save failed").wait_for()
            page.get_by_label("Question 2", exact=True).fill("This answer must survive a refresh.")
            page.get_by_role("status").filter(has_text="Saved").wait_for()
            before = json.loads((fixture.study / "session.json").read_text())
            started = before["trials"][before["active_trial"]]["started_at"]
            confidence = page.get_by_label("Confidence for question 2", exact=True)
            confidence.fill("75")
            page.get_by_role("status").filter(has_text="Saved").wait_for()
            confidence.fill("")
            page.get_by_role("status").filter(has_text="Saved").wait_for()
            exposure = page.get_by_label("I used or saw an unassigned aid during this reading")
            note = page.get_by_label("Exposure or delivery note")
            exposure.check()
            note.fill("Saw an unassigned explanation.")
            page.get_by_role("status").filter(has_text="Saved").wait_for()
            page.reload()
            page.frame_locator("#aid").get_by_role(
                "heading", name="Frozen Lens CI fixture"
            ).wait_for(timeout=3000)
            assert (
                page.get_by_label("Question 2", exact=True).input_value()
                == "This answer must survive a refresh."
            )
            assert exposure.is_checked()
            assert note.input_value() == "Saw an unassigned explanation."
            assert confidence.input_value() == ""
            page.screenshot(path=tmp_path / "exposure-reload.png", full_page=True)
            page.get_by_label("Question 3", exact=True).fill(
                "Submitted immediately, without waiting for autosave."
            )
            page.screenshot(path=str(out / "active.png"), full_page=True)
            page.get_by_role("button", name="Submit reading", exact=True).click()
            page.get_by_role("button", name="Prepare next reading").wait_for()
            saved = json.loads((fixture.study / "session.json").read_text())
            first = next(t for t in saved["trials"].values() if t["state"] == "submitted")
            assert first["started_at"] == started
            assert first["cross_exposure_submit"] == {
                "saw_other_aid": True,
                "note": "Saw an unassigned explanation.",
            }
            assert first["answers"]["q3"] == "Submitted immediately, without waiting for autosave."
            page.get_by_role("button", name="Prepare next reading").click()
            page.get_by_role("button", name="Start timed reading").click()
            exposure.wait_for()
            assert not exposure.is_checked()
            assert note.input_value() == ""
            page.get_by_role("button", name="Abort reading", exact=True).click()
            page.get_by_role("button", name="Close study", exact=True).click()
            page.get_by_text("Study closed", exact=True).wait_for()
            page.screenshot(path=str(out / "closed.png"), full_page=True)
            assert not errors, errors
            browser.close()
    finally:
        httpd.shutdown()
        httpd.server_close()
