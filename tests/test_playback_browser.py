"""Real UI/AudioContext error and retry handling; no claims about human hearing."""

import asyncio
import os
import subprocess
from playwright.sync_api import sync_playwright, expect
from hosting.google_voice import VoiceError
from test_browser import live
from test_playback_cache import wav


class RecoveringVoice:
    enabled = True
    fail = True

    async def speak(self, *args):
        if self.fail:
            raise VoiceError(
                429, "Read-aloud reached the voice service limit. Try later."
            )
        return wav()


def test_read_aloud_error_is_specific_mic_off_and_retry_works():
    voice = RecoveringVoice()
    with live(voice) as base, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.add_init_script("localStorage.setItem('apni-narration','screen-reader')")
        if os.getenv("APNI_PLAYBACK_BASELINE"):
            source = subprocess.check_output(
                ["git", "show", "b79eb18:web/app.js"]
            ).decode("utf-8")
            page.route(
                "**/app.js",
                lambda route: route.fulfill(
                    body=source, content_type="text/javascript"
                ),
            )
        page.goto(base)
        expect(page.locator("#editor")).to_be_visible()
        page.locator("[data-action=read_question]").click()
        expect(page.locator("#notice")).to_contain_text("voice service limit")
        expect(page.locator("#audio-status")).to_contain_text("unavailable")
        expect(page.locator("#mic")).to_have_attribute("aria-pressed", "false")
        voice.fail = False
        page.locator("[data-action=read_question]").click()
        expect(page.locator("#audio-status")).to_contain_text(
            "Choose the microphone", timeout=12000
        )
        expect(page.locator("#notice")).to_have_text("")
        expect(page.locator("#answers")).to_have_text("")
        browser.close()


def test_stop_during_late_read_failure_keeps_stopped_status():
    class DelayedVoice:
        enabled = True

        async def speak(self, *args):
            await asyncio.sleep(1)
            raise VoiceError(429, "Old failure must stay hidden")

    with live(DelayedVoice()) as base, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.add_init_script("localStorage.setItem('apni-narration','screen-reader')")
        page.goto(base)
        expect(page.locator("#editor")).to_be_visible()
        page.locator("[data-action=read_question]").click()
        expect(page.locator("#audio-status")).to_contain_text("Reading aloud")
        page.locator("#stop").click()
        page.wait_for_timeout(1300)
        expect(page.locator("#audio-status")).to_contain_text("Stopped")
        expect(page.locator("#notice")).to_have_text("")
        browser.close()
