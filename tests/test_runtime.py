"""Disposable running-stack checks. Generated voice is never a human trial."""

import io
import os
import wave
import httpx
import pytest

pytestmark = pytest.mark.real_speech


def endpoints():
    return os.getenv("APP_URL", "http://localhost:8080"), os.getenv(
        "SPEECH_URL", "http://speech:8001"
    )


def test_installed_neural_voices_produce_real_pcm_and_cached_audio():
    _, speech = endpoints()
    health = httpx.get(speech + "/health").json()
    assert health["recognition"]["state"] == "ready"
    assert health["synthesis"]["engine"].startswith("Kokoro")
    for lang, text in [
        ("en", "Your words are ready. Please check the spelling before you approve."),
        ("hi", "अपने शब्द सुनिए। सहेजने से पहले जाँचें।"),
    ]:
        assert health["synthesis"]["languages"][lang]["state"] == "ready"
        body = {"text": text, "language": lang}
        a = httpx.post(speech + "/synthesize", json=body, timeout=95)
        a.raise_for_status()
        with wave.open(io.BytesIO(a.content)) as audio:
            assert audio.getnchannels() == 1 and audio.getsampwidth() == 2
            assert audio.getframerate() == 24000 and audio.getnframes() > 2400
        b = httpx.post(speech + "/synthesize", json=body, timeout=95)
        assert a.content == b.content


@pytest.mark.browser
def test_synthetic_english_microphone_to_exact_teacher_receipt(tmp_path):
    """Real recorder, Turbo and SQLite; no assertion of human accuracy or usability."""
    from playwright.sync_api import sync_playwright, expect

    base, speech = endpoints()
    generated = httpx.post(
        speech + "/synthesize",
        json={
            "text": "Plants use sunlight and water to make their food.",
            "language": "en",
        },
        timeout=95,
    )
    generated.raise_for_status()
    path = tmp_path / "synthetic-answer.wav"
    path.write_bytes(generated.content)
    with sync_playwright() as p:
        browser = p.chromium.launch(
            args=[
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
                f"--use-file-for-fake-audio-capture={path}",
            ]
        )
        page = browser.new_page()
        page.goto(base)
        expect(page.locator("#editor")).to_be_visible()
        page.locator("#writing-settings").evaluate("el=>el.open=true")
        page.locator("#sr-mode").check()
        expect(page.locator("#mic")).to_be_enabled()
        page.locator("#mic").click()
        expect(page.locator("#mic")).to_have_attribute("aria-pressed", "true")
        page.wait_for_timeout(4500)
        if page.locator("#mic").get_attribute("aria-pressed") == "true":
            page.locator("#mic").click()
        expect(page.locator("#proposal-text")).not_to_be_empty(timeout=150000)
        proposed = page.locator("#proposal-text").inner_text()
        assert "plants" in proposed.lower() and "sunlight" in proposed.lower(), proposed
        page.locator("#read-done").click()
        page.locator("#yes").click()
        expect(page.locator("#answers")).to_contain_text(proposed)
        page.get_by_role("button", name="Review assignment", exact=True).click()
        page.locator("#read-done").click()
        page.locator("#yes").click()
        expect(page.locator("#receipt")).to_contain_text("Sent to your teacher")
        d = page.evaluate(
            "async()=> (await (await import('/storage.js')).read()).state"
        )
        page.request.post(base + "/api/teacher/login", data={"password": "demo-kalam"})
        receipt = page.request.get(base + "/api/teacher/submissions").json()
        row = next(r for r in receipt if r["draftId"] == d["id"])
        assert row["snapshot"]["questions"][0]["sentences"][0]["text"] == proposed
        page.goto(base + "/teacher/print/" + row["id"])
        expect(page.locator(".answer")).to_have_text(proposed)
        browser.close()
