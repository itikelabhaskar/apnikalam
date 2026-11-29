"""Independent-review reproductions; actual controller and isolated storage."""

import pytest
from playwright.sync_api import expect
from test_review_browser import enter, narration, review_page as ui_fixture
from test_turns import approve, done, turn

review_page = ui_fixture
pytestmark = pytest.mark.browser


def receipt(store):
    draft = store.draft("p1", "a1-v1")
    draft = approve(store, turn(store, draft, "text", text="My immutable answer."))
    draft = done(store, turn(store, draft, "submit"))
    p = draft["proposal"]
    r = store.submit(
        draft["id"],
        "review-receipt",
        {
            "eventId": "review-delivery",
            "expectedVersion": draft["turnSeq"],
            "proposalId": p["id"],
            "replyNonce": p["replyNonce"],
            "contentRevision": draft["contentRevision"],
        },
    )
    return draft["id"], r


def teacher_receipt(page, url):
    page.goto(url + "/teacher")
    page.locator("#password").fill("demo-kalam")
    page.locator("#login-form button").click()
    page.locator("#inbox a").first.click()


def test_feedback_actions_and_failed_fetch_never_discard_active_capture(review_page):
    page, _, store, _, seen = review_page
    _, delivered = receipt(store)
    store.add_receipt_note(delivered["id"], "listen-note", "Please add an example.")
    enter(page)
    page.locator("#feedback-refresh").click()
    expect(page.locator("#feedback-list button")).to_be_visible()
    narration(page)
    page.locator("#mic").click()
    expect(page.locator("#mic")).to_have_attribute("aria-pressed", "true")
    page.locator("#feedback-list button").click()
    expect(page.locator("#mic")).to_have_attribute("aria-pressed", "true")
    page.route(
        "**/feedback*",
        lambda route: route.fulfill(
            status=503, json={"detail": "temporarily unavailable"}
        ),
    )
    page.locator("#feedback-refresh").click()
    expect(page.locator("#feedback-status")).to_contain_text("Could not")
    expect(page.locator("#mic")).to_have_attribute("aria-pressed", "true")
    assert seen == []


def test_note_playback_cannot_cancel_pending_microphone_permission(review_page):
    page, _, store, _, _ = review_page
    _, delivered = receipt(store)
    store.add_receipt_note(delivered["id"], "pending-note", "Please add an example.")
    enter(page)
    page.locator("#feedback-refresh").click()
    expect(page.locator("#feedback-list button")).to_be_visible()
    narration(page)
    page.evaluate("""() => {
      const get = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      navigator.mediaDevices.getUserMedia = (...args) => new Promise((resolve, reject) => {
        window.allowMicrophone = () => get(...args).then(resolve, reject);
      });
    }""")
    page.locator("#mic").click()
    page.wait_for_function("() => typeof window.allowMicrophone === 'function'")
    page.locator("#feedback-list button").click()
    expect(page.locator("#feedback-status")).to_contain_text("Finish or cancel")
    page.evaluate("() => window.allowMicrophone()")
    expect(page.locator("#mic")).to_have_attribute("aria-pressed", "true")


def test_extra_large_long_context_fits_320_css_pixels(review_page):
    page, _, store, _, _ = review_page
    long_assignment = store.assignment(
        {
            "title": "W" * 112,
            "subject": "Science",
            "pupils": ["p1"],
            "questions": [{"text": "Q" * 160 + "अ" * 160, "glossary": []}],
        }
    )
    page.set_viewport_size({"width": 320, "height": 900})
    page.get_by_role("button", name="Text size: Standard", exact=True).click()
    page.get_by_role("button", name="Text size: Large", exact=True).click()
    page.get_by_role("button", name="High contrast: Off", exact=True).click()
    draft = store.draft("p1", long_assignment["id"])
    page.route("**/api/workspace", lambda route: route.fulfill(json=draft))
    page.reload()
    page.locator("#writing-settings").evaluate("el=>el.open=true")
    expect(page.locator("#editor")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert (
        page.locator(".display-settings button").first.evaluate(
            "el => parseFloat(getComputedStyle(el).fontSize)"
        )
        >= 18
    )


def test_note_saved_but_refresh_failed_is_reported_as_saved(review_page):
    page, url, store, _, _ = review_page
    _, delivered = receipt(store)
    teacher_receipt(page, url)
    page.route(
        "**/notes",
        lambda route: (
            route.fulfill(status=503, json={"detail": "list unavailable"})
            if route.request.method == "GET"
            else route.continue_()
        ),
    )
    page.locator("#teacher-note-text").fill("A committed note")
    page.locator("#teacher-note-save").click()
    expect(page.locator("#teacher-note-status")).to_contain_text("saved")
    expect(page.locator("#teacher-note-text")).to_have_value("")
    assert "unsent" not in page.locator("#teacher-note-status").inner_text()
    assert len(store.receipt_notes(delivered["id"])) == 1


def test_unacknowledged_note_keeps_same_operation_after_reload(review_page):
    page, url, store, _, _ = review_page
    _, delivered = receipt(store)
    teacher_receipt(page, url)
    lost = []

    def lose_ack(route):
        if route.request.method == "POST" and not lost:
            route.fetch()
            lost.append(True)
            route.abort("connectionfailed")
        else:
            route.continue_()

    page.route("**/notes", lose_ack)
    page.locator("#teacher-note-text").fill("Retry this same note")
    page.locator("#teacher-note-save").click()
    expect(page.locator("#teacher-note-status")).to_contain_text("Retry")
    page.reload()
    expect(page.locator("#teacher-note-text")).to_have_value("Retry this same note")
    page.locator("#teacher-note-save").click()
    expect(page.locator("#teacher-note-status")).to_contain_text("saved")
    assert len(store.receipt_notes(delivered["id"])) == 1
    expect(
        page.get_by_role("button", name="Text size: Standard", exact=True)
    ).to_be_visible()
