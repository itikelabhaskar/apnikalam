"""Direct-entry journeys. Scripted speech verifies routing, never speech accuracy."""

import pytest
from pathlib import Path
from playwright.sync_api import expect
from test_review_browser import open_settings, close_settings, change_language
from test_review_browser import review_page as fixture, capture, narration

review_page = fixture
pytestmark = [pytest.mark.browser, pytest.mark.readback_on]


def test_direct_entry_has_no_person_or_assignment_gate(review_page):
    page, _, _, _, _ = review_page
    expect(page.locator("#editor")).to_be_visible()
    expect(page.locator("#question-text")).to_contain_text("green plants")
    assert page.locator("#choices,#picker").count() == 0
    assert "choose your name" not in page.locator("body").inner_text().lower()
    expect(page.locator("#language")).to_have_value("en")
    expect(page.locator("#mic")).to_be_enabled()


def test_english_spoken_sentence_reply_and_exact_teacher_receipt(review_page):
    page, url, store, queue, _ = review_page
    narration(page)
    queue.extend(
        ["Plants use sunlight to make food.", "yes", "Kalam review assignment", "yes"]
    )
    capture(page)
    expect(page.locator("#proposal-text")).to_contain_text(
        "Plants use sunlight", timeout=15000
    )
    capture(page)
    expect(page.locator("#answers")).to_contain_text(
        "Plants use sunlight", timeout=15000
    )
    # Automatic reply windows and later dictation are real controller captures.
    capture(page)
    expect(page.locator("#proposal-title")).to_contain_text(
        "complete assignment", timeout=15000
    )
    capture(page)
    expect(page.locator("#receipt")).to_contain_text(
        "Sent to your teacher", timeout=15000
    )
    rows = store.submissions()
    assert len(rows) == 1
    assert (
        rows[0]["snapshot"]["questions"][0]["sentences"][0]["text"]
        == "Plants use sunlight to make food."
    )


def test_language_switch_never_rewrites_approved_words(review_page):
    page, _, store, _, _ = review_page
    page.locator("#typed > summary").click()
    page.locator("#typed-text").fill("My EXACT answer: DNA, dna.")
    page.locator("#typed-submit").click()
    expect(page.locator("#language")).to_be_disabled()
    page.locator("#read-done").click()
    page.locator("#yes").click()
    change_language(page, "hi-Latn")
    expect(page.locator("#question-text")).to_contain_text("Hare paudhe")
    expect(page.locator("#answers")).to_contain_text("My EXACT answer: DNA, dna.")
    expect(page.locator("#roman-hint")).to_be_visible()
    change_language(page, "hi")
    expect(page.locator("#question-text")).to_have_attribute("lang", "hi")
    expect(page.locator("#question-text")).to_contain_text("हरे पौधे")
    expect(page.locator("#answers")).to_contain_text("My EXACT answer: DNA, dna.")
    page.reload()
    expect(page.locator("#language")).to_have_value("hi")


def test_english_repair_flow_without_pointing_at_a_word(review_page):
    page, _, _, queue, _ = review_page
    narration(page)
    queue.extend(
        [
            "Plants use photo synthesis.",
            "Kalam repair words",
            "three to four",
            "Kalam word list",
            "one",
            "yes",
        ]
    )
    capture(page)
    expect(page.locator("#proposal-text")).to_have_text(
        "Plants use photo synthesis.", timeout=15000
    )
    capture(page)
    expect(page.locator("#menu")).to_be_visible(timeout=15000)
    capture(page)
    expect(page.locator("#selected-span")).to_be_visible(timeout=20000)
    expect(page.locator("#selected-text")).to_have_text("photo synthesis")
    capture(page)
    expect(page.locator("#menu-title")).to_contain_text("word list", timeout=15000)
    capture(page)
    expect(page.locator("#proposal-text")).to_have_text(
        "Plants use photosynthesis.", timeout=15000
    )
    capture(page)
    expect(page.locator("#answers")).to_contain_text(
        "Plants use photosynthesis.", timeout=20000
    )


def test_stop_cancels_and_settings_cannot_interrupt_capture(review_page):
    page, _, _, _, seen = review_page
    narration(page)
    page.locator("#mic").click()
    expect(page.locator("#mic")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#language")).to_be_disabled()
    expect(page.locator("#voice-preview")).to_be_disabled()
    page.keyboard.press("Escape")
    expect(page.locator("#mic")).to_have_attribute("aria-pressed", "false")
    expect(page.locator("#language")).to_be_enabled()
    assert not seen


def test_missing_voice_offers_deliberate_screen_reader_path(review_page):
    page, _, _, _, _ = review_page
    narration(page)
    page.route(
        "**/api/read/**",
        lambda route: route.fulfill(status=503, json={"detail": "Voice preparing"}),
    )
    page.locator("#typed > summary").click()
    page.locator("#typed-text").fill("My own words.")
    page.locator("#typed-submit").click()
    expect(page.locator("#use-reader")).to_be_visible()
    expect(page.locator("#yes")).to_be_disabled()
    page.locator("#use-reader").click()
    expect(page.locator("#read-done")).to_be_focused()
    page.locator("#read-done").click()
    expect(page.locator("#yes")).to_be_enabled()


def test_stop_during_permission_releases_settings_without_late_capture(review_page):
    page, _, _, _, seen = review_page
    narration(page)
    page.evaluate("""() => {
      const get = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      navigator.mediaDevices.getUserMedia = (...args) => new Promise((resolve, reject) => {
        window.allowMicrophone = () => get(...args).then(resolve, reject);
      });
    }""")
    page.locator("#mic").click()
    page.wait_for_function("typeof window.allowMicrophone === 'function'")
    expect(page.locator("#language")).to_be_disabled()
    page.keyboard.press("Escape")
    expect(page.locator("#language")).to_be_enabled()
    expect(page.locator("#sr-mode")).to_be_enabled()
    page.evaluate("window.allowMicrophone()")
    page.wait_for_timeout(600)
    expect(page.locator("#mic")).to_have_attribute("aria-pressed", "false")
    assert not seen


def test_first_listen_gesture_unlocks_audio_and_never_opens_mic(review_page):
    page, _, _, _, _ = review_page
    narration(page)
    page.evaluate(
        """() => {window.played=0;const start=AudioBufferSourceNode.prototype.start;AudioBufferSourceNode.prototype.start=function(...a){window.played++;return start.apply(this,a)}}"""
    )
    page.locator('[data-action="read_question"]').click()
    page.wait_for_function("() => window.played > 0", timeout=5000)
    expect(page.locator("#mic")).not_to_have_attribute("aria-pressed", "true")


def test_hindi_interface_never_translates_literal_answer_words(review_page):
    page, _, _, _, _ = review_page
    change_language(page, "hi")
    page.locator("#typed").evaluate("el=>el.open=true")
    page.locator("#typed-text").fill("Teacher Ready? Student!")
    page.locator("#typed-submit").click()
    expect(page.locator("#proposal-text")).to_have_text("Teacher Ready? Student!")
    page.locator("#read-done").click()
    page.locator("#yes").click()
    expect(page.locator("#answers p")).to_have_text("Teacher Ready? Student!")


def test_passive_second_tab_never_claims_recording_ownership(review_page):
    page, url, _, _, _ = review_page
    narration(page)
    page.locator("#mic").click()
    expect(page.locator("#mic")).to_have_attribute("aria-pressed", "true")
    before = page.evaluate(
        "async()=> (await (await import('/storage.js')).read()).owner"
    )
    second = page.context.new_page()
    second.goto(url)
    expect(second.locator("#editor")).to_be_visible()
    after = page.evaluate(
        "async()=> (await (await import('/storage.js')).read()).owner"
    )
    assert after == before
    expect(page.locator("#mic")).to_have_attribute("aria-pressed", "true")
    second.close()


def test_clean_previous_pointer_survives_the_new_entry_flow(review_page):
    page, _, store, _, _ = review_page
    old = store.draft("p1", "a1-v1")
    page.evaluate(
        "async d => {const disk=await import('/storage.js');await disk.save({draftId:d.id,state:d})}",
        old,
    )
    page.reload()
    expect(page.locator("#editor")).to_be_visible()
    actual = page.evaluate(
        "async()=> (await (await import('/storage.js')).read()).draftId"
    )
    assert actual == old["id"]


def test_voice_preview_after_stop_does_not_restart_recording(review_page):
    page, _, _, _, _ = review_page
    narration(page)
    page.locator("#mic").click()
    expect(page.locator("#mic")).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Escape")
    open_settings(page)
    page.locator("#voice-preview").click()
    page.wait_for_timeout(1200)
    expect(page.locator("#mic")).not_to_have_attribute("aria-pressed", "true")


def test_normal_reload_keeps_the_same_tab_owner_without_a_gate(review_page):
    page, _, _, _, _ = review_page
    owner = page.evaluate(
        "async()=> (await (await import('/storage.js')).read()).owner"
    )
    page.reload()
    expect(page.locator("#mic")).to_be_enabled()
    expect(page.locator("#recovery-bar")).to_be_hidden()
    assert (
        page.evaluate("async()=> (await (await import('/storage.js')).read()).owner")
        == owner
    )


def test_missing_clean_workspace_keeps_a_local_recovery_and_can_restart(review_page):
    page, _, store, _, _ = review_page
    current = page.evaluate(
        "async()=> (await (await import('/storage.js')).read()).state"
    )
    with store.transaction() as c:
        c.execute("DELETE FROM events WHERE draft_id=?", (current["id"],))
        c.execute("DELETE FROM drafts WHERE id=?", (current["id"],))
    page.reload()
    expect(page.locator("#restore")).to_have_text("Start a new writing practice")
    assert page.evaluate(
        "async()=>Boolean(await (await import('/storage.js')).previousRecovery())"
    )
    close_settings(page)
    page.locator("#restore").click()
    expect(page.locator("#mic")).to_be_enabled()
    replacement = page.evaluate(
        "async()=> (await (await import('/storage.js')).read()).draftId"
    )
    assert replacement != current["id"]
    assert (
        page.evaluate(
            "async()=> (await (await import('/storage.js')).previousRecovery()).draftId"
        )
        == current["id"]
    )


def test_teacher_writing_link_opens_selected_question_without_roster(review_page):
    page, url, store, _, _ = review_page
    work = store.assignment(
        {
            "title": "Observation",
            "subject": "Science",
            "pupils": ["p1"],
            "questions": [{"text": "What did you observe today?", "glossary": []}],
        }
    )
    page.goto(url + "/?assignment=" + work["id"] + "&pupil=p1")
    expect(page.locator("#question-text")).to_have_text("What did you observe today?")
    close_settings(page)
    page.locator("#restore").click()
    expect(page.locator("#mic")).to_be_enabled()
    expect(page.locator("#language")).to_have_value("en")
    assert page.locator("#picker,#choices").count() == 0


@pytest.mark.parametrize("kind", ["typed", "audio"])
def test_missing_server_draft_preserves_pending_content_for_download(
    review_page, kind, tmp_path
):
    import base64
    import json
    from test_speech import wav

    page, _, store, _, _ = review_page
    current = page.evaluate(
        "async()=> (await (await import('/storage.js')).read()).state"
    )
    audio = wav()
    page.evaluate(
        """async ({kind, d, audio}) => {
      const disk=await import('/storage.js');
      const value={draftId:d.id,state:d};
      if(kind==='typed') value.event={eventId:'unsent', action:'text', text:'Unsent EXACT words: Teacher Student!'};
      else value.audio={draftId:d.id,jobId:'retained-wav',binding:{purpose:'dictation'},blob:new Blob([Uint8Array.from(atob(audio),c=>c.charCodeAt(0))],{type:'audio/wav'})};
      await disk.save(value);
    }""",
        {"kind": kind, "d": current, "audio": base64.b64encode(audio).decode()},
    )
    with store.transaction() as c:
        c.execute("DELETE FROM events WHERE draft_id=?", (current["id"],))
        c.execute("DELETE FROM drafts WHERE id=?", (current["id"],))
    page.reload()
    expect(page.locator("#restore")).to_have_text("Start a new writing practice")
    open_settings(page)
    with page.expect_download() as saved:
        page.locator("#download-recovery").click()
    copy = json.loads(Path(saved.value.path()).read_text())
    if kind == "typed":
        assert copy["pendingEvent"]["text"] == "Unsent EXACT words: Teacher Student!"
    else:
        with page.expect_download() as recording:
            page.locator("#download-recording").click()
        assert Path(recording.value.path()).read_bytes() == audio
    close_settings(page)
    page.locator("#restore").click()
    expect(page.locator("#mic")).to_be_enabled()
    assert (
        page.evaluate("async()=> (await (await import('/storage.js')).read()).draftId")
        != current["id"]
    )
    saved = page.evaluate(
        "async()=> {const d=await (await import('/storage.js')).previousRecovery();return {event:d.event,job:d.audio?.jobId}}"
    )
    assert (
        saved["event"]["eventId"] == "unsent"
        if kind == "typed"
        else saved["job"] == "retained-wav"
    )


@pytest.mark.parametrize("lang", ["en", "hi", "hi-Latn"])
def test_decision_controls_have_the_selected_language(review_page, lang):
    page, _, _, _, _ = review_page
    if lang != "en":
        change_language(page, lang)
    page.locator("#typed").evaluate("el=>el.open=true")
    page.locator("#typed-text").fill("My literal answer.")
    page.locator("#typed-submit").click()
    expect(page.locator("#yes")).to_have_attribute("lang", lang)
    expect(page.locator("#no")).to_have_attribute("lang", lang)


def test_preparing_recognition_explains_disabled_mic_at_point_of_use(review_page):
    page, _, _, _, _ = review_page
    page.route(
        "**/api/health",
        lambda r: r.fulfill(
            json={
                "recognition": {"state": "preparing"},
                "synthesis": {
                    "state": "ready",
                    "languages": {
                        "en": {"state": "ready"},
                        "hi": {"state": "preparing"},
                    },
                },
            }
        ),
    )
    page.reload()
    expect(page.locator("#mic")).to_be_disabled()
    expect(page.locator("#audio-status")).to_contain_text("preparing")
    expect(page.locator("#audio-status")).to_contain_text("Type instead")
    expect(page.locator("#mic")).to_have_attribute("aria-describedby", "audio-status")
