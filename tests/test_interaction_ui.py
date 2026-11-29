"""Default flow and real pointer/keyboard contracts for panels and draft actions."""

import pytest
from playwright.sync_api import expect
from test_review_browser import review_page as fixture, capture

review_page = fixture
pytestmark = pytest.mark.browser


def test_help_hover_outside_close_and_settings_focus(review_page):
    page, _, _, _, _ = review_page
    page.locator("#help-toggle").click()
    expect(page.locator("#help-panel")).to_be_visible()
    page.locator("#help-toggle").hover()
    assert page.locator("#help-toggle").evaluate(
        "el=>getComputedStyle(el).color !== getComputedStyle(el).backgroundColor"
    )
    page.locator("#question-text").click()
    expect(page.locator("#help-panel")).to_be_hidden()
    page.locator("#help-toggle").click()
    page.locator("#help-close").click()
    expect(page.locator("#help-toggle")).to_be_focused()
    page.locator("#settings-toggle").click()
    expect(page.locator("#settings-panel")).to_be_visible()
    expect(page.locator("#language")).to_be_visible()
    expect(page.locator("#readback-enabled")).not_to_be_checked()
    page.keyboard.press("Alt+m")
    expect(page.locator("#mic")).not_to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Escape")
    expect(page.locator("#settings-panel")).to_be_hidden()
    expect(page.locator("#settings-toggle")).to_be_focused()


def test_default_answer_command_and_final_send_are_separate(review_page):
    page, _, store, queue, _ = review_page
    queue.append("It uses photosynthesis.")
    capture(page)
    expect(page.locator("#answers")).to_contain_text("It uses photosynthesis.")
    expect(page.locator("#proposal")).to_be_hidden()
    assert not store.submissions()
    queue.append("column review assignment")
    capture(page)
    expect(page.locator("#review-questions")).to_contain_text("It uses photosynthesis.")
    assert "column review assignment" not in page.locator("#answers").inner_text()
    expect(page.locator("#yes")).to_be_enabled()
    assert not store.submissions()
    queue.append("send to teacher")
    capture(page)
    expect(page.locator("#receipt")).to_contain_text("Sent to your teacher")
    assert len(store.submissions()) == 1


def test_remove_draft_row_and_dismiss_receipt_keep_delivered_copy(review_page):
    page, _, store, _, _ = review_page
    page.locator("#typed").evaluate("el=>el.open=true")
    page.locator("#typed-text").fill("My own answer.")
    page.locator("#typed-submit").click()
    expect(page.locator("#answers")).to_contain_text("My own answer.")
    page.get_by_role("button", name="Remove sentence 1", exact=True).click()
    expect(page.locator("#answers")).to_be_empty()
    page.locator("#advanced-tools").evaluate("el=>el.open=true")
    page.locator('[data-command="undo"]').click()
    expect(page.locator("#answers")).to_contain_text("My own answer.")
    page.locator('[data-command="submit"]').click()
    page.locator("#yes").click()
    expect(page.locator("#receipt")).to_be_visible()
    original = store.submissions()[0]
    page.locator("#receipt-close").click()
    expect(page.locator("#receipt")).to_be_hidden()
    assert store.submissions()[0] == original


def test_settings_backdrop_large_text_and_help_reflow(review_page):
    from test_accessibility import scan

    page, _, _, _, _ = review_page
    page.set_viewport_size({"width": 320, "height": 900})
    page.locator("#settings-toggle").click()
    page.get_by_role("button", name="Text size: Standard", exact=True).click()
    page.get_by_role("button", name="Text size: Large", exact=True).click()
    page.get_by_role("button", name="High contrast: Off", exact=True).click()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert scan(page)["violations"] == []
    page.mouse.click(3, 3)
    expect(page.locator("#settings-panel")).to_be_hidden()
    expect(page.locator("#settings-toggle")).to_be_focused()
    page.locator("#help-toggle").click()
    bounds = page.locator("#help-panel").bounding_box()
    assert 0 <= bounds["x"] and bounds["x"] + bounds["width"] <= 320
    assert bounds["y"] + bounds["height"] <= 900
    assert scan(page)["violations"] == []
    page.keyboard.press("Escape")
    expect(page.locator("#help-panel")).to_be_hidden()


def test_optional_readback_is_persisted_and_requires_confirmation(review_page):
    page, _, store, _, _ = review_page
    page.locator("#settings-toggle").click()
    page.locator("#readback-enabled").check()
    # Wait for the preference's server acknowledgement before an ordinary reload.
    expect(page.locator("#readback-enabled")).to_be_enabled()
    expect(page.locator("#readback-enabled")).to_be_checked()
    page.locator("#settings-close").click()
    page.reload()
    expect(page.locator("#editor")).to_be_visible()
    page.locator("#typed").evaluate("el=>el.open=true")
    page.locator("#typed-text").fill("These are my words.")
    page.locator("#typed-submit").click()
    expect(page.locator("#proposal")).to_be_visible()
    expect(page.locator("#answers")).to_be_empty()
    expect(page.locator("#yes")).to_be_disabled()
    page.locator("#read-done").click()
    page.locator("#yes").click()
    expect(page.locator("#answers")).to_contain_text("These are my words.")
    assert not store.submissions()


def test_saved_work_banner_dismiss_does_not_claim_or_remove_work(review_page):
    page, url, _, _, _ = review_page
    page.locator("#typed").evaluate("el=>el.open=true")
    page.locator("#typed-text").fill("Keep this draft.")
    page.locator("#typed-submit").click()
    expect(page.locator("#answers")).to_contain_text("Keep this draft.")
    second = page.context.new_page()
    second.goto(url)
    expect(second.locator("#recovery-bar")).to_be_visible()
    second.locator("#recovery-close").click()
    expect(second.locator("#recovery-bar")).to_be_hidden()
    expect(second.locator("#mic")).to_be_disabled()
    expect(page.locator("#mic")).to_be_enabled()
    second.locator("#settings-toggle").click()
    second.locator("#resume-workspace").click()
    expect(second.locator("#recovery-bar")).to_be_visible()
    expect(second.locator("#restore")).to_be_focused()
    expect(second.locator("#answers")).to_contain_text("Keep this draft.")
    second.close()


@pytest.mark.parametrize("panel", [None, "settings", "help"])
def test_escape_preserves_idle_retained_recording(review_page, panel):
    import base64
    from test_speech import wav

    page, _, store, _, _ = review_page
    d = page.evaluate("async()=> (await (await import('/storage.js')).read()).state")
    binding = {"purpose": "dictation", "nonce": d["nonce"], "baseTurnSeq": d["turnSeq"]}
    clip = wav()
    store.upload(d["id"], "retained", binding, clip)
    store.finish_job("retained", {"text": "Keep my words.", "raw": "Keep my words."})
    page.evaluate(
        """async ({binding,bytes})=>{
      const disk=await import('/storage.js'), r=await disk.read();
      await disk.save({...r,audio:{draftId:r.draftId,jobId:'retained',binding,
        blob:new Blob([Uint8Array.from(atob(bytes),c=>c.charCodeAt(0))],{type:'audio/wav'})}})}""",
        {"binding": binding, "bytes": base64.b64encode(clip).decode()},
    )
    page.reload()
    expect(page.locator("#restore")).to_be_visible()
    if panel:
        page.locator(f"#{panel}-toggle").click()
    page.keyboard.press("Escape")
    assert page.evaluate(
        "async()=> (await (await import('/storage.js')).read()).audio.blob.size"
    ) == len(clip)
    assert store.job(d["id"], "retained")["status"] == "ready"


def test_reloaded_final_review_uses_fresh_binding_and_allows_send(review_page):
    page, _, store, _, _ = review_page
    page.locator("#typed").evaluate("el=>el.open=true")
    page.locator("#typed-text").fill("My reviewed words.")
    page.locator("#typed-submit").click()
    page.locator('[data-command="submit"]').click()
    expect(page.locator("#yes")).to_be_enabled()
    old_nonce = page.evaluate(
        "async()=> (await (await import('/storage.js')).read()).state.nonce"
    )
    page.reload()
    expect(page.locator("#yes")).to_be_enabled()
    expect(page.locator("#no")).to_be_enabled()
    expect(page.locator("#mic")).to_be_enabled()
    assert (
        page.evaluate(
            "async()=> (await (await import('/storage.js')).read()).state.nonce"
        )
        != old_nonce
    )
    assert not store.submissions()
    page.locator("#yes").click()
    expect(page.locator("#receipt")).to_be_visible()
    assert (
        store.submissions()[0]["snapshot"]["questions"][0]["sentences"][0]["text"]
        == "My reviewed words."
    )


def test_help_keyboard_focus_and_panel_escape_preserves_live_capture(review_page):
    page, _, _, _, seen = review_page
    page.locator("#assignment-title").focus()
    page.keyboard.press("?")
    expect(page.locator("#help-close")).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.locator("#assignment-title")).to_be_focused()
    page.locator("#mic").click()
    expect(page.locator("#mic")).to_have_attribute("aria-pressed", "true")
    page.locator("#settings-toggle").click()
    page.keyboard.press("Escape")
    expect(page.locator("#settings-panel")).to_be_hidden()
    expect(page.locator("#mic")).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Escape")
    expect(page.locator("#mic")).to_have_attribute("aria-pressed", "false")
    assert not seen
