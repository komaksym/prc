from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Route, sync_playwright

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


@pytest.mark.parametrize(
    "failure",
    ["rejected", "disjoint_retry", "response_lost", "superseded_after_loss", "restored_after_loss"],
)
def test_failed_draft_retry_respects_newer_answers(
    make_paired: Any, tmp_path: Path, failure: str
) -> None:
    fixture = make_paired(pairs=1)
    kit.prepare_study(fixture.manifest, fixture.study)
    httpd, url = session.serve(fixture.study)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            old = browser.new_page()
            old.on("dialog", lambda dialog: dialog.accept())
            old.goto(url)
            old.locator("#prepare").click()
            old.locator("#start").click()
            restored = failure == "restored_after_loss"
            disjoint_retry = failure == "disjoint_retry"
            original = "Original answer" if restored else ""
            if restored:
                old.locator("#answer-q2").fill(original)
                old.get_by_text("Saved", exact=True).wait_for()
            newer = browser.new_page()
            newer.goto(url)
            assert newer.locator("#answer-q2").input_value() == original

            attempted: dict[str, Any] = {}

            def fail_once(route: Route) -> None:
                payload = route.request.post_data_json
                assert isinstance(payload, dict)
                attempted.update(payload)
                if failure not in {"rejected", "disjoint_retry"}:
                    assert route.fetch().ok
                    route.abort()
                else:
                    route.fulfill(status=503, json={"error": "Temporary autosave failure"})

            old.route("**/api/answers", fail_once, times=1)
            old.locator("#answer-q2").fill("Unacknowledged answer")
            old.get_by_text("Save failed", exact=False).wait_for()
            path = fixture.study / "session.json"
            trial_id = json.loads(path.read_text())["active_trial"]

            if failure == "response_lost":
                first_attempt = attempted.copy()
                old.route("**/api/answers", fail_once, times=1)
                old.locator("#answer-q2").fill("Edited after first response loss")
                old.get_by_text("Save failed", exact=False).wait_for()
                retry = old.request.post(
                    url + "/api/answers", data=attempted, headers={"Origin": url}
                )
                assert retry.ok
                trial = json.loads(path.read_text())["trials"][trial_id]
                assert trial["draft_fields"]["answers"]["q2"]["version"] == 2

                old.route(
                    "**/api/answers",
                    lambda route: route.abort(),
                    times=1,
                )
                old.locator("#answer-q2").fill("Edit that never reached the server")
                old.get_by_text("Save failed", exact=False).wait_for()
                old.locator("#answer-q2").fill("Latest answer after repeated failures")
                old.get_by_text("Saved", exact=True).wait_for()
                replay = old.request.post(
                    url + "/api/answers", data=first_attempt, headers={"Origin": url}
                )
                assert replay.status == 409
                trial = json.loads(path.read_text())["trials"][trial_id]
                assert trial["answers"] == {"q2": "Latest answer after repeated failures"}
                assert trial["draft_fields"]["answers"]["q2"]["version"] == 3
                old.screenshot(path=tmp_path / "lost-response-converged.png")
            else:
                if failure in {"superseded_after_loss", "restored_after_loss"}:
                    newer.reload()
                    assert newer.locator("#answer-q2").input_value() == "Unacknowledged answer"
                newest = original if restored else "Newer saved answer"
                conflicted_qid, independent_qid = ("q3", "q2") if disjoint_retry else ("q2", "q3")
                newer.locator(f"#answer-{conflicted_qid}").fill(newest)
                newer.get_by_text("Saved", exact=True).wait_for()
                with old.expect_response("**/api/answers") as autosave:
                    old.locator("#answer-q3").fill("Second pending answer")
                assert autosave.value.status == 409
                with old.expect_response("**/api/submit") as submit_retry:
                    old.locator("#submit").click()
                assert submit_retry.value.status == 409
                stale_payload = autosave.value.request.post_data_json
                assert isinstance(stale_payload, dict)
                assert submit_retry.value.request.post_data_json == stale_payload
                assert stale_payload["answers"] == {
                    "q2": "Unacknowledged answer",
                    "q3": "Second pending answer",
                }
                old.get_by_text("Copy your pending edits", exact=False).wait_for()
                assert old.locator("#answer-q2").input_value() == "Unacknowledged answer"
                assert old.locator("#answer-q3").input_value() == "Second pending answer"
                old.screenshot(path=tmp_path / f"{failure}-conflict.png")
                old.reload()
                independent = stale_payload["answers"][independent_qid]
                assert old.locator(f"#answer-{independent_qid}").input_value() == independent
                assert old.locator(f"#answer-{conflicted_qid}").input_value() == newest
                old.screenshot(path=tmp_path / f"{failure}-resumed.png")
                saved = json.loads(path.read_text())
                assert saved["active_trial"] == trial_id
                trial = saved["trials"][trial_id]
                assert trial["answers"] == {conflicted_qid: newest, independent_qid: independent}
                replay = old.request.post(
                    url + "/api/answers", data=stale_payload, headers={"Origin": url}
                )
                assert replay.status == 409
                assert json.loads(path.read_text())["trials"][trial_id] == trial
            browser.close()
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize("action", ["submit", "abort"])
def test_conflicting_completion_does_not_save_superseded_draft(
    make_paired: Any, tmp_path: Path, action: str
) -> None:
    fixture = make_paired(pairs=1)
    kit.prepare_study(fixture.manifest, fixture.study)
    httpd, url = session.serve(fixture.study)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page()
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(url)
            page.locator("#prepare").click()
            page.locator("#start").click()
            page.route(
                "**/api/answers",
                lambda route: route.fulfill(status=503, json={"error": "Temporary save failure"}),
                times=1,
            )
            page.locator("#answer-q2").fill("Obsolete answer")
            page.get_by_text("Temporary save failure").wait_for()
            other = browser.new_page()
            other.goto(url)
            other.locator("#answer-q3").fill("Other tab answer")
            other.get_by_text("Saved", exact=True).wait_for()

            page.locator("#answer-q2").fill("Corrected answer")
            page.locator("#answer-q3").fill("Conflicting answer")
            with page.expect_response(f"**/api/{action}") as submitted:
                page.locator(f"#{action}").click()
            assert submitted.value.status == 409
            page.get_by_text("Copy your pending edits", exact=False).wait_for()
            page.screenshot(path=tmp_path / f"failed-{action}.png")
            assert page.locator("#answer-q2").input_value() == "Corrected answer"
            saved = json.loads((fixture.study / "session.json").read_text())
            assert saved["trials"][saved["active_trial"]]["answers"] == {"q3": "Other tab answer"}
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
