"""Real controller/AudioWorklet/SQLite, scripted ASR and explicit carrier audio.

This verifies routing and recovery, not recognition, acoustics or human usability.
"""

import collections
import contextlib
import math
import os
from pathlib import Path
import socket
import struct
import threading
import time
import wave
import io
import pytest
import uvicorn
from fastapi import FastAPI, Request, HTTPException
from playwright.sync_api import sync_playwright, expect
import server.main as main
from fastapi import Response

pytestmark = [pytest.mark.browser, pytest.mark.readback_on]


@contextlib.contextmanager
def serve(app):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.02)
    assert server.started
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        sock.close()


@pytest.fixture
def review_page(tmp_path, monkeypatch):
    transcripts = collections.deque()
    requests = []
    speech = FastAPI()

    @speech.get("/health")
    def health():
        return {"recognition": {"state": "ready"}, "synthesis": {"state": "ready"}}

    @speech.post("/transcribe")
    async def transcribe(request: Request):
        await request.body()
        text = transcripts.popleft() if transcripts else ""
        requests.append(text)
        if isinstance(text, HTTPException):
            raise text
        return {"text": text, "raw": text}

    @speech.post("/synthesize")
    def synthesize(body: dict):
        # Controller tests deliberately do not assess the production neural voice.
        audio = io.BytesIO()
        with wave.open(audio, "wb") as output:
            output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            output.writeframes(b"\0\0" * 6400)
        return Response(audio.getvalue(), media_type="audio/wav")

    path = tmp_path / "carrier.wav"
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        output.writeframes(
            b"".join(
                struct.pack(
                    "<h", int(5000 * math.sin(i * 0.15)) if 4800 <= i < 126400 else 0
                )
                for i in range(128000)
            )
        )
    with serve(speech) as speech_url:
        monkeypatch.setattr(main, "SPEECH", speech_url)
        app = main.create_app(tmp_path / "class.db")
        with serve(app) as url, sync_playwright() as p:
            browser = p.chromium.launch(
                args=[
                    "--use-fake-ui-for-media-stream",
                    "--use-fake-device-for-media-stream",
                    f"--use-file-for-fake-audio-capture={path}",
                ]
            )
            page = browser.new_context().new_page()
            baseline = os.getenv("APNI_REVIEW_BASELINE")
            if baseline:

                def baseline_response(name):
                    content = Path(baseline, name).read_bytes()
                    return lambda route: route.fulfill(
                        body=content, content_type="text/javascript"
                    )

                for name in ["app.js", "audio.js"]:
                    page.route("**/" + name, baseline_response(name))
            page.add_init_script("""{
              const start=AudioBufferSourceNode.prototype.start;
              AudioBufferSourceNode.prototype.start=function(...args){this.playbackRate.value=8;return start.apply(this,args);};
            }""")
            page.goto(url)
            expect(page.locator("#editor")).to_be_visible()
            screen_reader(page, True)
            page.wait_for_function(
                "()=>!document.querySelector('#speech-health').textContent.includes('जाँची')"
            )
            # The editor appears before its initial Resume acknowledgement. Test
            # setup must not force an assignment takeover across that outbox write.
            page.wait_for_function("""async()=>{
              const disk=await import('/storage.js'), r=await disk.read();
              return r.state?.turnSeq > 0 && !r.event;
            }""")
            yield page, url, app.state.store, transcripts, requests
            browser.close()


def enter(page):
    # Retained Hindi contracts run on the old fixture assignment, without a picker.
    response = page.request.post(
        page.url.rstrip("/") + "/api/drafts",
        data={"pupilId": "p1", "assignmentId": "a1-v1"},
    )
    assert response.ok
    d = response.json()
    page.evaluate(
        "async d=>{const disk=await import('/storage.js');await disk.acquire({draftId:d.id,state:d})}",
        d,
    )
    page.reload()
    expect(page.locator("#editor")).to_be_visible()
    if page.locator("#restore").is_visible():
        page.locator("#restore").click()
    expect(page.locator("#mic")).to_be_enabled()
    page.locator("#assignment-title").focus()


def narration(page):
    # Test setup: configure the narration preference after button-only roster setup.
    page.locator("#sr-mode").evaluate(
        "el=>{el.checked=false;el.dispatchEvent(new Event('change'));}"
    )


def capture(page):
    # Atomically choose start versus finish; automatic reply opening may race a
    # Playwright click that was queued while the same button was disabled.
    page.wait_for_function("() => !document.querySelector('#mic').disabled")
    page.locator("#mic").evaluate(
        "el=>{if(el.getAttribute('aria-pressed')!=='true')el.click()}"
    )
    page.wait_for_function(
        "()=>document.querySelector('#mic').getAttribute('aria-pressed')==='true'"
    )
    page.wait_for_timeout(1700)
    page.locator("#mic").evaluate(
        "el=>{if(el.getAttribute('aria-pressed')==='true')el.click()}"
    )


def outbox_clear(page):
    page.wait_for_function(
        "async()=>{const d=await import('/storage.js');return !(await d.read()).audio;}",
        timeout=12000,
    )


@pytest.mark.parametrize("failure", ["empty", "unusable_upload"])
def test_failed_recognition_clears_recording_and_reopens_current_turn(
    review_page, failure
):
    page, url, store, queue, seen = review_page
    enter(page)
    narration(page)
    queue.append("")
    if failure == "unusable_upload":
        page.route(
            "**/audio/**",
            lambda route: (
                route.fulfill(status=422, json={"detail": "रिकॉर्डिंग साफ़ नहीं मिली"})
                if route.request.method == "PUT"
                else route.continue_()
            ),
        )
    capture(page)
    page.wait_for_function(
        "()=>document.querySelector('#mic').getAttribute('aria-pressed')==='true'",
        timeout=15000,
    )
    outbox_clear(page)
    assert seen == ([""] if failure == "empty" else [])
    expect(page.locator("#mic")).to_be_enabled()
    d = store.draft("p1", "a1-v1")
    assert not d["proposal"] and not d["sentences"]
    assert "आवाज़ समझ नहीं आई" in " ".join(s["text"] for s in d["speech"])


def test_spoken_yes_reaches_approval_through_the_controller(review_page):
    page, url, store, queue, seen = review_page
    enter(page)
    narration(page)
    queue.extend(["नदी के पास पेड़ है।", "हाँ"])
    capture(page)
    expect(page.locator("#proposal")).to_be_visible()
    page.wait_for_function(
        "()=>document.querySelector('#mic').getAttribute('aria-pressed')==='true'",
        timeout=15000,
    )
    capture(page)
    expect(page.locator("#answers")).to_contain_text("नदी के पास पेड़ है।")
    outbox_clear(page)
    assert seen == ["नदी के पास पेड़ है।", "हाँ"]


def test_refused_button_and_spoken_menu_reply_do_not_block_capture(review_page):
    page, url, store, queue, seen = review_page
    enter(page)
    page.get_by_text("Type instead", exact=True).click()
    page.locator("#typed-text").fill("भारत एक महान देश है")
    page.get_by_role("button", name="Read back this text", exact=True).click()
    page.get_by_role("button", name="Repair words", exact=True).click()
    page.locator('[data-action="page_previous"]').click()
    expect(page.locator("#mode-label")).to_have_text("Select words")
    expect(page.locator("#mic")).to_be_enabled()
    narration(page)
    queue.append("गलत नंबर")
    capture(page)
    outbox_clear(page)
    page.wait_for_function(
        "()=>document.querySelector('#mic').getAttribute('aria-pressed')==='true'",
        timeout=15000,
    )
    assert "नंबर समझ नहीं आया" in " ".join(
        s["text"] for s in store.draft("p1", "a1-v1")["speech"]
    )
    queue.append("एक")
    capture(page)
    try:
        expect(page.locator("#mode-label")).to_have_text("Choose a replacement")
    except AssertionError:
        raise AssertionError(
            {
                "transcripts": seen,
                "state": store.draft("p1", "a1-v1"),
                "notice": page.locator("#notice").inner_text(),
            }
        )
    outbox_clear(page)


def test_start_cannot_discard_a_retained_recording(review_page):
    page, url, store, queue, seen = review_page
    d = store.draft("p1", "a1-v1")
    page.evaluate(
        """async d=>{const disk=await import('/storage.js');await disk.save({draftId:d.id,state:d,audio:{draftId:d.id,jobId:'retained',blob:new Blob(['audio'])}});} """,
        d,
    )
    page.reload()
    expect(page.locator("#notice")).to_contain_text("recording or change is waiting")
    assert page.locator("#picker").count() == 0
    assert page.evaluate(
        "async()=>Boolean((await (await import('/storage.js')).read()).audio)"
    )
    expect(page.locator("#restore")).to_be_visible()


def test_direct_entry_is_not_changed_by_unrelated_assignment_versions(review_page):
    page, _, store, _, _ = review_page
    store.assignment(
        {
            "family": "a1",
            "title": "New classroom version",
            "subject": "Science",
            "questions": [{"text": "New question"}],
            "pupils": ["p1"],
        }
    )
    page.reload()
    expect(page.locator("#question-text")).to_contain_text("green plants")
    assert page.locator("#choices,#picker").count() == 0


def test_an_offline_browser_signal_does_not_block_a_reachable_local_server(review_page):
    page, url, store, queue, seen = review_page
    enter(page)
    page.evaluate("()=>window.dispatchEvent(new Event('offline'))")
    page.get_by_text("Type instead", exact=True).click()
    page.locator("#typed-text").fill("स्थानीय काम जारी है")
    page.get_by_role("button", name="Read back this text", exact=True).click()
    expect(page.locator("#proposal-text")).to_contain_text("स्थानीय काम जारी है")


def test_server_error_exposes_reconnect_and_replays_the_same_event(review_page):
    page, url, store, queue, seen = review_page
    enter(page)
    page.route(
        "**/turns",
        lambda route: route.fulfill(
            status=503, json={"detail": "सेवा अस्थायी रूप से उपलब्ध नहीं"}
        ),
    )
    page.get_by_text("Type instead", exact=True).click()
    page.locator("#typed-text").fill("रसीद की प्रतीक्षा")
    page.get_by_role("button", name="Read back this text", exact=True).click()
    expect(page.locator("#reconnect")).to_be_visible()
    expect(page.locator("#notice")).to_have_attribute("aria-live", "polite")
    assert page.evaluate(
        "async()=>Boolean((await (await import('/storage.js')).read()).event)"
    )
    page.unroute("**/turns")
    page.locator("#reconnect").click()
    expect(page.locator("#proposal-text")).to_contain_text("रसीद की प्रतीक्षा")


def test_stop_during_failure_cleanup_cannot_reopen_capture(review_page):
    page, url, store, queue, seen = review_page
    enter(page)
    narration(page)
    held = []

    def cleanup(route):
        if route.request.method == "DELETE" and not held:
            held.append(route)
        else:
            route.continue_()

    page.route("**/audio/**", cleanup)
    queue.append("")
    capture(page)
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(20)
    assert held, "failure cleanup did not reach cancellation"
    before = store.draft("p1", "a1-v1")["turnSeq"]
    page.locator("#stop").click()
    outbox_clear(page)
    held[0].continue_()
    page.wait_for_timeout(2000)
    assert page.locator("#mic").get_attribute("aria-pressed") == "false"
    assert store.draft("p1", "a1-v1")["turnSeq"] == before


def test_wait_notice_does_not_abandon_a_running_recognition(review_page):
    page, url, store, queue, seen = review_page
    enter(page)
    narration(page)
    held = []

    def upload(route):
        if route.request.method == "PUT" and not held:
            held.append(route)
        else:
            route.continue_()

    page.route("**/audio/**", upload)
    queue.append("मेरे अपने शब्द")
    capture(page)
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(20)
    assert held
    page.locator("#advanced-tools").evaluate("el=>el.open=true")
    page.get_by_role("button", name="Hear command help", exact=True).click()
    held[0].continue_()
    expect(page.locator("#proposal-text")).to_contain_text("मेरे अपने शब्द")
    outbox_clear(page)


def open_settings(page):
    if page.locator("#settings-panel").count() and not page.locator(
        "#settings-panel"
    ).evaluate("el=>el.open"):
        page.locator("#settings-toggle").click()


def close_settings(page):
    if page.locator("#settings-panel").count() and page.locator(
        "#settings-panel"
    ).evaluate("el=>el.open"):
        page.locator("#settings-close").click()


def screen_reader(page, enabled=True):
    page.locator("#sr-mode").evaluate(
        "(el,value)=>{el.checked=value;el.dispatchEvent(new Event('change'));}", enabled
    )


def change_language(page, language):
    open_settings(page)
    page.locator("#language").select_option(language)
    close_settings(page)
