"""Real application controller/server with isolated DB and explicit scripted ASR.

These are UI contracts, never measured microphone recognition or human trials.
"""

import pytest
from playwright.sync_api import expect
from test_review_browser import enter, review_page as ui_page_fixture

review_page = ui_page_fixture

pytestmark = pytest.mark.browser


def test_english_shell_keeps_real_voice_and_teacher_entry(review_page):
    page, _, _, _, _ = review_page
    expect(
        page.get_by_role("link", name="Apni Kalam, student workspace")
    ).to_be_visible()
    expect(page.get_by_role("link", name="Teacher", exact=True)).to_be_visible()
    expect(page.locator("#editor")).to_be_visible()
    assert page.locator("#picker").count() == 0
    assert "simulated" not in page.locator("body").inner_text().lower()
    assert page.locator("[data-simulated]").count() == 0


def test_classroom_start_is_not_buried_below_mobile_intro(review_page):
    page, _, _, _, _ = review_page
    page.set_viewport_size({"width": 375, "height": 844})
    page.locator("#writing-settings").evaluate("el=>el.open=false")
    assert page.locator("#mic").bounding_box()["y"] < 1000


def test_help_shortcut_does_not_steal_typing_or_confirm(review_page):
    page, _, _, _, _ = review_page
    page.keyboard.press("?")
    assert page.locator(".header-help").evaluate("el => el.open")
    page.keyboard.press("Escape")
    assert not page.locator(".header-help").evaluate("el => el.open")
    enter(page)
    page.locator("#typed > summary").click()
    page.locator("#typed-text").focus()
    page.keyboard.type("Is this my own answer?")
    expect(page.locator("#typed-text")).to_have_value("Is this my own answer?")
    assert not page.locator(".header-help").evaluate("el => el.open")


def test_teacher_signin_waits_for_controller(review_page):
    page, url, _, _, _ = review_page
    held = []
    page.route("**/teacher.js", lambda route: held.append(route))
    page.goto(url + "/teacher", wait_until="commit")
    expect(page.locator("#login-form button")).to_be_disabled()
    page.wait_for_function("() => document.querySelector('#password') !== null")
    assert held
    held[0].continue_()
    expect(page.locator("#login-form button")).to_be_enabled()


def test_display_preferences_persist_and_fit_mobile(review_page):
    page, _, _, _, _ = review_page
    page.get_by_role("button", name="Text size: Standard", exact=True).click()
    expect(page.locator("html")).to_have_attribute("data-text-size", "large")
    page.get_by_role("button", name="High contrast: Off", exact=True).click()
    expect(page.locator("html")).to_have_attribute("data-contrast", "high")
    page.reload()
    page.locator("#writing-settings").evaluate("el=>el.open=true")
    expect(page.locator("html")).to_have_attribute("data-text-size", "large")
    expect(
        page.get_by_role("button", name="High contrast: On", exact=True)
    ).to_have_attribute("aria-pressed", "true")
    page.set_viewport_size({"width": 375, "height": 900})
    enter(page)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_separate_teacher_note_reaches_student_without_changing_receipt(review_page):
    from test_turns import approve, done, turn

    page, url, store, _, _ = review_page
    draft = store.draft("p1", "a1-v1")
    draft = approve(store, turn(store, draft, "text", text="My exact answer."))
    draft = done(store, turn(store, draft, "submit"))
    proposal = draft["proposal"]
    receipt = store.submit(
        draft["id"],
        "ui-note-receipt",
        {
            "eventId": "ui-note-deliver",
            "expectedVersion": draft["turnSeq"],
            "proposalId": proposal["id"],
            "replyNonce": proposal["replyNonce"],
            "contentRevision": draft["contentRevision"],
        },
    )
    enter(page)
    expect(page.locator("#receipt")).to_be_visible()
    page.get_by_role("link", name="Open teacher inbox", exact=True).click()
    page.get_by_label("Teacher password").fill("demo-kalam")
    page.get_by_role("button", name="Sign in", exact=True).click()
    page.locator("#inbox a").first.click()
    page.locator("#teacher-note-text").fill(
        "Please add your own example. <b>literal</b>"
    )
    page.get_by_role("button", name="Save separate note", exact=True).click()
    expect(page.locator("#teacher-note-status")).to_contain_text("Teacher note saved")
    expect(page.locator(".answer").first).to_have_text("My exact answer.")
    assert store.submission(receipt["id"]) == receipt
    page.goto(url)
    page.locator("#writing-settings").evaluate("el=>el.open=true")
    if page.locator("#restore").is_visible():
        page.locator("#restore").click()
    page.locator("#feedback-refresh").click()
    expect(page.locator("#feedback-list")).to_contain_text(
        "Please add your own example. <b>literal</b>"
    )
    assert page.locator("#feedback-list b").count() == 0
    page.get_by_role("button", name="Listen to teacher note", exact=True).click()
    expect(page.locator("#announcement")).to_have_text(
        "Please add your own example. <b>literal</b>"
    )


@pytest.mark.parametrize("width", [375, 390, 768, 1440])
def test_question_answer_optional_context_order_and_keyboard(review_page, width):
    page, _, _, _, _ = review_page
    page.set_viewport_size({"width": width, "height": 900})
    enter(page)
    expect(page.locator("#question-extras")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#writing-settings").evaluate("el=>el.open=false")
    if width < 800:
        question = page.locator("#question-context").bounding_box()
        answer = page.locator("#answer-card").bounding_box()
        extras = page.locator("#question-extras").bounding_box()
        assert question["y"] < answer["y"] < extras["y"]
        assert answer["y"] < 700, "The answer must not be buried under optional context"
    assert not page.locator("#glossary-details").evaluate("el => el.open")
    summary = page.locator("#glossary-details > summary")
    summary.focus()
    page.keyboard.press("Enter")
    assert page.locator("#glossary-details").evaluate("el => el.open")
    expect(page.locator("#question-glossary")).to_contain_text("photosynthesis")


def test_exact_range_repair_requires_review_and_reaches_teacher(review_page):
    page, _, _, _, _ = review_page
    page.set_viewport_size({"width": 390, "height": 900})
    enter(page)
    page.locator("#typed > summary").click()
    original = "नदी के पास photo synthesis है।"
    corrected = "नदी के पास photosynthesis है।"
    page.locator("#typed-text").fill(original)
    page.locator("#typed-submit").click()
    expect(page.locator("#proposal-text")).to_have_text(original)
    expect(page.locator("#yes")).to_be_disabled()
    page.get_by_role("button", name="Repair words", exact=True).click()
    page.get_by_label("First word", exact=True).fill("4")
    page.get_by_label("Last word", exact=True).fill("5")
    page.get_by_role("button", name="Select word range", exact=True).click()
    expect(page.locator("#selected-text")).to_have_text("photo synthesis")
    assert page.evaluate("document.activeElement.id") == "selected-span"
    expect(page.locator("#typed-label")).to_have_text(
        "Exact replacement for the selected words"
    )
    page.get_by_role("button", name="Teacher's word list", exact=True).click()
    page.get_by_role(
        "button", name="1. अंग्रेज़ी छोटे अक्षर photosynthesis", exact=True
    ).click()
    expect(page.locator("#before-text")).to_have_text(original)
    expect(page.locator("#proposal-text")).to_have_text(corrected)
    expect(
        page.get_by_role("button", name="Apply this change", exact=True)
    ).to_be_disabled()
    page.locator("#read-done").click()
    page.locator("#yes").click()
    expect(page.locator("#answers")).to_contain_text(corrected)
    page.get_by_role("button", name="Review assignment", exact=True).click()
    expect(page.locator("#review-questions")).to_contain_text("Not answered yet")
    expect(
        page.get_by_role("button", name="Confirm and send to teacher", exact=True)
    ).to_be_disabled()
    page.locator("#read-done").click()
    page.locator("#yes").click()
    expect(page.locator("#receipt")).to_contain_text("AK-")
    page.get_by_role("link", name="Open teacher inbox", exact=True).click()
    page.get_by_label("Teacher password").fill("demo-kalam")
    page.get_by_role("button", name="Sign in", exact=True).click()
    page.locator("#inbox a").first.click()
    expect(page.locator(".answer").first).to_have_text(corrected)
