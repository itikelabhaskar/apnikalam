"""Real recorder/controller; controlled WS messages are not ASR evidence."""

import math
import struct
import wave
from playwright.sync_api import sync_playwright, expect
from test_browser import live, wait_record
from test_voice import VoiceStub

SOCKET = """() => {
  window.sentLiveFrames=0;window.liveDelay=0;window.liveReply='Plants use sunlight.';
  window.WebSocket=class {
    readyState=0;bufferedAmount=0;
    constructor(){window.lastSocket=this;setTimeout(()=>{this.readyState=1;this.onopen?.()},20);}
    send(raw){const m=JSON.parse(raw);
      if(m.setup)setTimeout(()=>this.onmessage?.({data:JSON.stringify({setupComplete:{}})}),10);
      if(m.realtimeInput?.audio)window.sentLiveFrames++;
      if(m.realtimeInput?.activityEnd) {
        if(window.failFinal){this.close();return;}
        setTimeout(()=>this.onmessage?.({data:JSON.stringify({serverContent:{inputTranscription:{text:window.liveReply}}})}),window.liveDelay);
      }
    }
    close(){this.readyState=3;this.onclose?.();}
  };
  localStorage.setItem('apni-narration','screen-reader');
}"""


def clip(path):
    # Engineering tone provides non-silent PCM; recognition is controlled above.
    samples = (
        [0] * 32000
        + [int(1500 * math.sin(i * 0.13)) for i in range(24000)]
        + [0] * 48000
    )
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        f.writeframes(b"".join(struct.pack("<h", x) for x in samples))


def start(p, base, file):
    browser = p.chromium.launch(
        args=[
            "--use-fake-ui-for-media-stream",
            "--use-fake-device-for-media-stream",
            "--use-file-for-fake-audio-capture=" + str(file),
        ]
    )
    page = browser.new_page()
    page.add_init_script("(" + SOCKET + ")();")
    page.goto(base)
    expect(page.locator("#editor")).to_be_visible()
    expect(page.locator("#mic")).to_be_enabled()
    return browser, page


def test_recorder_stream_final_intent_and_exact_teacher_copy(tmp_path):
    file = tmp_path / "input.wav"
    clip(file)
    with live(VoiceStub()) as base, sync_playwright() as p:
        browser, page = start(p, base, file)
        page.locator("#mic").click()
        expect(page.locator("#answers")).to_contain_text(
            "Plants use sunlight.", timeout=25000
        )
        assert page.evaluate("window.sentLiveFrames") > 5
        record = wait_record(page, lambda r: r and not r.get("audio"))
        final = record["state"]["sentences"][0]["text"]
        # Same actual mic path, with a command misrecognition from the owner report.
        page.evaluate("window.liveReply='column review assignment'")
        page.locator("#mic").click()
        expect(page.locator("#proposal")).to_be_visible(timeout=25000)
        expect(page.locator("#answers")).not_to_contain_text("column")
        expect(page.locator("#yes")).to_be_enabled()
        assert page.request.get(base + "/api/teacher/submissions").json() == []
        page.locator("#yes").click()
        expect(page.locator("#receipt")).to_be_visible()
        row = page.request.get(base + "/api/teacher/submissions").json()[0]
        assert row["snapshot"]["questions"][0]["sentences"][0]["text"] == final
        browser.close()


def test_failed_final_keeps_wav_and_reload_reconnect_requires_approval(tmp_path):
    file = tmp_path / "input.wav"
    clip(file)
    with live(VoiceStub()) as base, sync_playwright() as p:
        browser, page = start(p, base, file)
        page.evaluate("window.failFinal=true")
        page.locator("#mic").click()
        expect(page.locator("#notice")).to_contain_text("disconnected", timeout=20000)
        retained = wait_record(page, lambda r: r and bool(r.get("audio")))
        assert (
            page.evaluate(
                "async()=> (await (await import('/storage.js')).read()).audio.blob.size"
            )
            > 44
        )
        assert not retained["state"]["sentences"]
        page.reload()
        expect(page.locator("#restore")).to_be_visible()
        page.locator("#restore").click()
        expect(page.locator("#proposal")).to_be_visible(timeout=20000)
        expect(page.locator("#proposal-text")).to_contain_text("Plants use sunlight.")
        assert (
            page.request.get(base + "/api/drafts/" + retained["draftId"]).json()[
                "sentences"
            ]
            == []
        )
        browser.close()


def test_disabled_voice_stops_retained_recording_and_unblocks_typing(tmp_path):
    file = tmp_path / "input.wav"
    clip(file)
    voice = VoiceStub()
    with live(voice) as base, sync_playwright() as p:
        browser, page = start(p, base, file)
        page.evaluate("window.failFinal=true")
        page.locator("#mic").click()
        expect(page.locator("#notice")).to_contain_text("disconnected", timeout=20000)
        wait_record(page, lambda r: r and bool(r.get("audio")))
        voice.enabled = False
        page.reload()
        expect(page.locator("#editor")).to_be_visible()
        page.locator("#stop").click()
        wait_record(page, lambda r: r and not r.get("audio"))
        page.locator("#typed").evaluate("el=>el.open=true")
        page.locator("#typed-text").fill("My typed answer still works.")
        page.locator("#typed-submit").click()
        expect(page.locator("#answers")).to_contain_text("My typed answer still works.")
        browser.close()


def test_stop_during_final_wait_never_applies_late_words(tmp_path):
    file = tmp_path / "input.wav"
    clip(file)
    with live(VoiceStub()) as base, sync_playwright() as p:
        browser, page = start(p, base, file)
        page.evaluate("window.liveDelay=4000")
        page.locator("#mic").click()
        record = wait_record(page, lambda r: r and bool(r.get("audio")))
        page.locator("#stop").click()
        page.wait_for_timeout(4500)
        assert (
            page.request.get(base + "/api/drafts/" + record["draftId"]).json()[
                "sentences"
            ]
            == []
        )
        expect(page.locator("#audio-status")).to_contain_text("Stopped")
        assert page.evaluate("window.lastSocket.readyState") == 3
        browser.close()
