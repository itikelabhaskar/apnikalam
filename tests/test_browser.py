"""Real browser, synthetic microphone. Never a human-speech or TalkBack claim."""

import os
import pytest


@pytest.mark.browser
@pytest.mark.real_speech
def test_offline_cancelled_recovery_never_creates_proposal():
    """Inject a retained WAV; delay job polling and lose the cancel request."""
    import base64
    import time
    from uuid import uuid4
    import httpx
    from playwright.sync_api import sync_playwright, expect

    base = os.getenv("APP_URL", "http://localhost:8080")
    speech = os.getenv("SPEECH_URL", "http://speech:8001")
    if os.getenv("SYNTHETIC_WAV"):
        from pathlib import Path

        audio = Path(os.environ["SYNTHETIC_WAV"]).read_bytes()
    else:
        result = httpx.post(
            speech + "/synthesize", json={"text": "नदी के पास एक पेड़ है।"}, timeout=30
        )
        result.raise_for_status()
        audio = result.content
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(base)
        page.get_by_label("स्क्रीन रीडर से सुनें").check()
        page.get_by_role("button", name="शुरू करें", exact=True).click()
        page.get_by_role("button", name="2. रवि", exact=True).click()
        page.get_by_role(
            "button", name="2. मेरे गाँव की बात · संस्करण 1", exact=True
        ).click()
        page.get_by_role("button", name="रद्द करो", exact=True).click()
        expect(page.locator("#mode-label")).to_have_text("आपकी बारी")
        d = page.request.post(
            base + "/api/drafts", data={"pupilId": "p2", "assignmentId": "a2-v1"}
        ).json()
        job = str(uuid4())
        url = base + "/api/drafts/" + d["id"] + "/audio/" + job
        binding = {
            "purpose": "dictation",
            "nonce": d["nonce"],
            "baseTurnSeq": d["turnSeq"],
        }
        response = page.request.put(
            url,
            data=audio,
            headers={
                "Content-Type": "audio/wav",
                "X-Purpose": "dictation",
                "X-Nonce": d["nonce"],
                "X-Turn-Seq": str(d["turnSeq"]),
            },
        )
        assert response.ok, response.text()
        for _ in range(100):
            result = page.request.get(url).json()
            if result["status"] not in ["queued", "running"]:
                break
            time.sleep(0.1)
        assert result["status"] == "ready", result
        page.evaluate(
            """async ({d,job,binding,encoded})=>{const {save}=await import('/storage.js');const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0));await save({draftId:d.id,state:d,audio:{draftId:d.id,jobId:job,binding,blob:new Blob([bytes],{type:'audio/wav'})}})}""",
            {
                "d": d,
                "job": job,
                "binding": binding,
                "encoded": base64.b64encode(audio).decode(),
            },
        )

        def delay(route):
            if route.request.method == "GET":
                route.fulfill(json={**result, "status": "running"})
            else:
                route.continue_()

        page.route("**/audio/" + job, delay)
        page.reload()
        page.get_by_role("button", name="पिछला काम खोलें", exact=True).click()
        page.wait_for_timeout(1200)
        page.context.set_offline(True)
        page.get_by_role("button", name="रोकें (Esc)", exact=True).click()
        page.wait_for_timeout(200)
        page.context.set_offline(False)
        page.unroute("**/audio/" + job, delay)
        page.get_by_role("button", name="कनेक्शन फिर जोड़ें", exact=True).click()
        expect(
            page.get_by_role("button", name="कनेक्शन फिर जोड़ें", exact=True)
        ).to_be_hidden(timeout=10000)
        expect(page.locator("#mode-label")).to_have_text("आपकी बारी", timeout=10000)
        assert page.request.get(url).json()["status"] == "cancelled"
        expect(page.locator("#proposal")).to_be_hidden()
        browser.close()


@pytest.mark.browser
def test_insecure_http_keeps_keyboard_fallback_functional():
    from playwright.sync_api import sync_playwright, expect

    base = os.getenv("INSECURE_APP_URL")
    if not base:
        pytest.skip("Compose-only insecure-origin fallback check")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(base)
        assert not page.evaluate("isSecureContext")
        page.get_by_label("स्क्रीन रीडर से सुनें").check()
        page.get_by_role("button", name="शुरू करें", exact=True).click()
        page.get_by_role("button", name="1. आशा", exact=True).click()
        page.get_by_role(
            "button", name="1. हमारे आसपास का विज्ञान · संस्करण 1", exact=True
        ).click()
        page.get_by_role("button", name="रद्द करो", exact=True).click()
        page.get_by_text("कीबोर्ड विकल्प", exact=True).click()
        page.get_by_label("कीबोर्ड से वाक्य").fill("माइक के बिना भी मेरे शब्द")
        page.get_by_role("button", name="पाठ सुनें", exact=True).click()
        expect(page.locator("#proposal-text")).to_have_text("माइक के बिना भी मेरे शब्द")
        page.get_by_role("button", name="पढ़ लिया, जवाब दें", exact=True).click()
        page.get_by_role("button", name="हाँ, स्वीकार करें", exact=True).click()
        expect(page.locator("#answers")).to_contain_text("माइक के बिना भी मेरे शब्द")
        browser.close()


@pytest.mark.browser
@pytest.mark.real_speech
def test_stop_while_readback_ack_is_pending_does_not_reopen_capture():
    import io
    import wave
    import json
    from playwright.sync_api import sync_playwright, expect

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(b"\0" * 8000)
    held = []
    with sync_playwright() as p:
        browser = p.chromium.launch(
            args=[
                "--autoplay-policy=no-user-gesture-required",
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
            ]
        )
        page = browser.new_page()
        page.route(
            "**/api/picker/read*",
            lambda r: r.fulfill(content_type="audio/wav", body=buffer.getvalue()),
        )
        page.route(
            "**/api/read/**",
            lambda r: r.fulfill(content_type="audio/wav", body=buffer.getvalue()),
        )
        page.goto(os.getenv("APP_URL", "http://localhost:8080"))
        page.get_by_role("button", name="शुरू करें", exact=True).click()
        page.get_by_role("button", name="1. आशा", exact=True).click()
        page.get_by_role(
            "button", name="1. हमारे आसपास का विज्ञान · संस्करण 1", exact=True
        ).click()
        page.get_by_role("button", name="रद्द करो", exact=True).click()
        page.get_by_role("button", name="रोकें (Esc)", exact=True).click()

        def delay(route):
            body = json.loads(route.request.post_data)
            if body["action"] == "readback_done":
                held.append((route, route.fetch()))
            else:
                route.continue_()

        page.route("**/api/drafts/*/turns", delay)
        page.get_by_text("कीबोर्ड विकल्प", exact=True).click()
        page.get_by_label("कीबोर्ड से वाक्य").fill("रुकने का परीक्षण")
        page.get_by_role("button", name="पाठ सुनें", exact=True).click()
        for _ in range(100):
            page.wait_for_timeout(50)
            if held:
                break
        assert held
        page.get_by_role("button", name="रोकें (Esc)", exact=True).click()
        held[0][0].fulfill(response=held[0][1])
        expect(page.locator("#mode-label")).to_have_text("आपका निर्णय")
        page.wait_for_timeout(800)
        assert page.locator("#mic").get_attribute("aria-pressed") != "true"
        browser.close()


@pytest.mark.browser
@pytest.mark.real_speech
def test_app_narration_opens_next_turn_after_readback_and_save():
    """Synthetic mic + mock TTS; verifies hands-free turn ownership, not ASR."""
    import io
    import wave
    from playwright.sync_api import sync_playwright, expect

    wav = io.BytesIO()
    with wave.open(wav, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(b"\0" * 8000)
    with sync_playwright() as p:
        browser = p.chromium.launch(
            args=[
                "--autoplay-policy=no-user-gesture-required",
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
            ]
        )
        page = browser.new_page()
        page.route(
            "**/api/picker/read*",
            lambda route: route.fulfill(content_type="audio/wav", body=wav.getvalue()),
        )
        page.route(
            "**/api/read/**",
            lambda route: route.fulfill(content_type="audio/wav", body=wav.getvalue()),
        )
        page.goto(os.getenv("APP_URL", "http://localhost:8080"))
        page.get_by_role("button", name="शुरू करें", exact=True).click()
        expect(page.locator("#picker-listen")).to_have_attribute(
            "aria-pressed", "true", timeout=10000
        )
        page.get_by_role("button", name="रोकें", exact=True).click()
        page.get_by_role("button", name="1. आशा", exact=True).click()
        page.get_by_role(
            "button", name="1. हमारे आसपास का विज्ञान · संस्करण 1", exact=True
        ).click()
        page.get_by_role("button", name="रद्द करो", exact=True).click()
        page.get_by_role("button", name="रोकें (Esc)", exact=True).click()
        page.get_by_text("कीबोर्ड विकल्प", exact=True).click()
        page.get_by_label("कीबोर्ड से वाक्य").fill("अपना लिखा वाक्य")
        page.get_by_role("button", name="पाठ सुनें", exact=True).click()
        expect(page.locator("#mode-label")).to_have_text("आपका निर्णय", timeout=10000)
        expect(page.locator("#mic")).to_have_attribute(
            "aria-pressed", "true", timeout=10000
        )
        page.get_by_role("button", name="हाँ, स्वीकार करें", exact=True).click()
        expect(page.locator("#mode-label")).to_have_text("आपकी बारी")
        expect(page.locator("#mic")).to_have_attribute(
            "aria-pressed", "true", timeout=10000
        )
        page.get_by_role("button", name="रोकें (Esc)", exact=True).click()
        browser.close()


@pytest.mark.browser
def test_conflict_requires_readback_in_this_tab():
    from playwright.sync_api import sync_playwright, expect
    from uuid import uuid4

    base = os.getenv("APP_URL", "http://localhost:8080")
    with sync_playwright() as p:
        browser = p.chromium.launch(
            args=[
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
            ]
        )
        page = browser.new_page()
        page.goto(base)
        page.get_by_label("स्क्रीन रीडर से सुनें").check()
        page.get_by_role("button", name="शुरू करें", exact=True).click()
        page.get_by_role("button", name="1. आशा", exact=True).click()
        page.get_by_role(
            "button", name="1. हमारे आसपास का विज्ञान · संस्करण 1", exact=True
        ).click()
        page.get_by_role("button", name="रद्द करो", exact=True).click()
        expect(page.locator("#mode-label")).to_have_text("आपकी बारी")
        d = page.request.post(
            base + "/api/drafts", data={"pupilId": "p1", "assignmentId": "a1-v1"}
        ).json()

        def event(action, **kw):
            nonlocal d
            result = page.request.post(
                base + "/api/drafts/" + d["id"] + "/turns",
                data={
                    "eventId": str(uuid4()),
                    "expectedVersion": d["turnSeq"],
                    "action": action,
                    **kw,
                },
            )
            assert result.ok, result.text()
            d = result.json()

        event("text", text="दूसरे पन्ने का नया प्रस्ताव")
        event(
            "readback_done",
            proposalId=d["proposal"]["id"],
            promptNonce=d["proposal"]["promptNonce"],
        )
        page.get_by_role("button", name="मदद", exact=True).click()
        expect(page.locator("#notice")).to_contain_text("फिर सुनें")
        expect(
            page.get_by_role("button", name="हाँ, स्वीकार करें", exact=True)
        ).to_be_disabled()
        page.get_by_role("button", name="दोबारा पढ़ो", exact=True).click()
        expect(
            page.get_by_role("button", name="पढ़ लिया, जवाब दें", exact=True)
        ).to_be_visible()
        browser.close()


@pytest.mark.browser
def test_keyboard_entry_and_responsive_width(tmp_path):
    from playwright.sync_api import sync_playwright, expect

    with sync_playwright() as p:
        browser = p.chromium.launch(
            args=[
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
            ]
        )
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(os.getenv("APP_URL", "http://localhost:8080"))
        assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
        page.screenshot(path=str(tmp_path / "mobile-start.png"), full_page=True)

        def tab_to(id):
            for _ in range(60):
                page.keyboard.press("Tab")
                if page.evaluate("document.activeElement.id") == id:
                    return
            raise AssertionError("Keyboard focus did not reach " + id)

        tab_to("sr-mode")
        page.keyboard.press("Space")
        tab_to("begin")
        page.keyboard.press("Enter")
        expect(page.locator("#picker")).to_be_visible()
        for _ in range(30):
            page.keyboard.press("Tab")
            if page.evaluate("document.activeElement.textContent") == "1. आशा":
                break
        else:
            raise AssertionError("Pupil not keyboard reachable")
        page.keyboard.press("Enter")
        for _ in range(30):
            page.keyboard.press("Tab")
            if (
                page.evaluate("document.activeElement.textContent")
                == "1. हमारे आसपास का विज्ञान · संस्करण 1"
            ):
                break
        else:
            raise AssertionError("Assignment not keyboard reachable")
        page.keyboard.press("Enter")
        expect(page.locator("#editor")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
        page.evaluate("window.scrollTo(0,document.documentElement.scrollHeight*0.4)")
        assert page.locator("#mic").evaluate(
            "el=>{const r=el.getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight}"
        )
        page.screenshot(path=str(tmp_path / "mobile-answer.png"), full_page=True)
        page.keyboard.press("Escape")
        expect(page.locator("#audio-status")).to_contain_text("रोक दिया")
        browser.close()


@pytest.mark.browser
def test_teacher_authors_assignment_and_new_version():
    from playwright.sync_api import sync_playwright, expect
    from uuid import uuid4

    title = "अवलोकन अभ्यास " + uuid4().hex[:6]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(os.getenv("APP_URL", "http://localhost:8080") + "/teacher")
        page.get_by_label("टीचर पासवर्ड").fill("demo-kalam")
        page.get_by_role("button", name="लॉग इन", exact=True).click()
        page.get_by_label("नाम", exact=True).fill("मीरा")
        page.get_by_label("कक्षा", exact=True).fill("11")
        page.get_by_role("button", name="विद्यार्थी सहेजें", exact=True).click()
        expect(page.locator("#message")).to_have_text("विद्यार्थी जोड़ा गया।")
        page.get_by_label("काम का नाम").fill(title)
        page.get_by_label("विषय", exact=True).fill("विज्ञान")
        page.locator("#questions textarea").nth(0).fill("अपने शब्दों में आज का अनुभव लिखिए।")
        page.locator("#questions textarea").nth(1).fill(
            "DNA | अंग्रेज़ी बड़े अक्षर डी एन ए\nनदी | न द बड़ी ई की मात्रा"
        )
        page.get_by_role("button", name="नया संस्करण सहेजें", exact=True).click()
        expect(page.locator("#assignments")).to_contain_text(title + " · संस्करण 1")
        page.get_by_label("नया या पुराना काम").select_option(label=title + " · संस्करण 1")
        page.locator("#questions textarea").nth(0).fill("दूसरा अनुभव लिखिए।")
        page.get_by_role("button", name="नया संस्करण सहेजें", exact=True).click()
        expect(page.locator("#assignments")).to_contain_text(title + " · संस्करण 2")
        browser.close()


@pytest.mark.browser
def test_stop_resume_restarts_only_current_segment(tmp_path):
    """Mock TTS WAV isolates playback boundaries; no physical echo evidence."""
    import io
    import wave
    from playwright.sync_api import sync_playwright, expect

    data = io.BytesIO()
    with wave.open(data, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(b"\0" * (16000 * 2))
    with sync_playwright() as p:
        browser = p.chromium.launch(
            args=[
                "--autoplay-policy=no-user-gesture-required",
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
            ]
        )
        page = browser.new_page()
        reads = []
        page.route(
            "**/api/picker/read*",
            lambda route: route.fulfill(content_type="audio/wav", body=data.getvalue()),
        )

        def read(route):
            reads.append(route.request.url)
            route.fulfill(content_type="audio/wav", body=data.getvalue())

        page.route("**/api/read/**", read)
        page.goto(os.getenv("APP_URL", "http://localhost:8080"))
        page.get_by_role("button", name="शुरू करें", exact=True).click()
        page.get_by_role("button", name="1. आशा", exact=True).click()
        page.get_by_role(
            "button", name="1. हमारे आसपास का विज्ञान · संस्करण 1", exact=True
        ).click()
        page.get_by_role("button", name="रद्द करो", exact=True).click()
        page.wait_for_timeout(1600)
        page.get_by_text("कीबोर्ड विकल्प", exact=True).click()
        page.get_by_label("कीबोर्ड से वाक्य").fill("अपना वाक्य")
        reads.clear()
        page.get_by_role("button", name="पाठ सुनें", exact=True).click()
        page.wait_for_timeout(1400)
        assert len(reads) == 2, reads
        current = reads[-1]
        page.get_by_role("button", name="रोकें (Esc)", exact=True).click()
        assert page.get_by_role(
            "button", name="हाँ, स्वीकार करें", exact=True
        ).is_disabled()
        page.get_by_role("button", name="आवाज़ फिर चलाएँ", exact=True).click()
        page.wait_for_timeout(200)
        assert reads[-1] == current, reads
        page.get_by_role("button", name="रोकें (Esc)", exact=True).click()
        expect(page.locator("#mode-label")).to_have_text("पहले सुनें")
        browser.close()


@pytest.mark.browser
def test_pupil_teacher_keyboard_flow():
    from playwright.sync_api import sync_playwright, expect

    with sync_playwright() as p:
        browser = p.chromium.launch(
            args=[
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
                "--autoplay-policy=no-user-gesture-required",
            ]
        )
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(os.getenv("APP_URL", "http://localhost:8080"))
        page.get_by_label("स्क्रीन रीडर से सुनें").check()
        page.get_by_role("button", name="शुरू करें", exact=True).click()
        page.get_by_role("button", name="1. आशा", exact=True).click()
        page.get_by_role(
            "button", name="1. हमारे आसपास का विज्ञान · संस्करण 1", exact=True
        ).click()
        page.get_by_role("button", name="रद्द करो", exact=True).click()
        expect(page.locator("#mode-label")).to_have_text("आपकी बारी")
        page.get_by_text("कीबोर्ड विकल्प", exact=True).click()
        page.evaluate(
            "window.announcements=0;new MutationObserver(records=>window.announcements+=records.length).observe(document.getElementById('announcement'),{childList:true})"
        )
        page.get_by_label("कीबोर्ड से वाक्य").fill("नदी के पास photo synthesis है।")
        page.get_by_role("button", name="पाठ सुनें", exact=True).click()
        expect(page.locator("#proposal-text")).to_have_text(
            "नदी के पास photo synthesis है।"
        )
        assert page.get_by_role(
            "button", name="हाँ, स्वीकार करें", exact=True
        ).is_disabled()
        assert page.evaluate("window.announcements") == 1
        page.get_by_role("button", name="पढ़ लिया, जवाब दें", exact=True).click()
        page.get_by_role("button", name="नहीं, बदलना है", exact=True).click()
        page.get_by_role("button", name="शब्द चुनो", exact=True).click()
        page.get_by_label("पहला शब्द").fill("4")
        page.get_by_label("आखिरी शब्द").fill("5")
        page.get_by_role("button", name="सीमा चुनें", exact=True).click()
        page.get_by_role("button", name="सूची", exact=True).click()
        page.get_by_role(
            "button", name="1. अंग्रेज़ी छोटे अक्षर photosynthesis", exact=True
        ).click()
        page.get_by_role("button", name="पढ़ लिया, जवाब दें", exact=True).click()
        page.get_by_role("button", name="हाँ, स्वीकार करें", exact=True).click()
        page.get_by_role("button", name="जमा करो", exact=True).click()
        page.get_by_role("button", name="पढ़ लिया, जवाब दें", exact=True).click()
        page.get_by_role("button", name="हाँ, स्वीकार करें", exact=True).click()
        page.get_by_text("AK-", exact=False).first.wait_for()
        page.reload()
        expect(page.get_by_label("स्क्रीन रीडर से सुनें")).to_be_checked()
        page.get_by_role("button", name="पिछला काम खोलें", exact=True).click()
        expect(page.locator("#answers")).to_contain_text("नदी के पास photosynthesis है।")
        page.goto(os.getenv("APP_URL", "http://localhost:8080") + "/teacher")
        page.get_by_label("टीचर पासवर्ड").fill("demo-kalam")
        page.get_by_role("button", name="लॉग इन", exact=True).click()
        page.locator("#inbox a").first.click()
        assert (
            "नदी के पास photosynthesis है।" in page.locator(".answer").first.inner_text()
        )
        assert (
            page.locator(".answer").first.evaluate(
                "el=>getComputedStyle(el).whiteSpace"
            )
            == "pre-wrap"
        )
        page.evaluate("document.fonts.ready")
        assert page.evaluate('document.fonts.check("18px KalamText")')
        page.emulate_media(media="print")
        assert not page.locator("#print").is_visible()
        assert (
            page.evaluate("getComputedStyle(document.documentElement).backgroundColor")
            == "rgb(255, 255, 255)"
        )
        page.screenshot(
            path=os.getenv("PRINT_SCREENSHOT", "/tmp/apni-print.png"), full_page=True
        )
        assert not errors, errors
        browser.close()


@pytest.mark.browser
def test_lost_ack_replays_single_outbox_without_duplicate():
    from playwright.sync_api import sync_playwright, expect
    import json

    with sync_playwright() as p:
        browser = p.chromium.launch(
            args=[
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
            ]
        )
        page = browser.new_page()
        page.goto(os.getenv("APP_URL", "http://localhost:8080"))
        page.get_by_label("स्क्रीन रीडर से सुनें").check()
        page.get_by_role("button", name="शुरू करें", exact=True).click()
        page.get_by_role("button", name="2. रवि", exact=True).click()
        page.get_by_role(
            "button", name="2. मेरे गाँव की बात · संस्करण 1", exact=True
        ).click()
        page.get_by_role("button", name="रद्द करो", exact=True).click()
        expect(page.locator("#mode-label")).to_have_text("आपकी बारी")
        page.get_by_text("कीबोर्ड विकल्प", exact=True).click()
        lost = []

        def lose_ack(route):
            body = json.loads(route.request.post_data)
            if body["action"] == "text" and not lost:
                lost.append(body["eventId"])
                route.fetch()
                route.abort("connectionfailed")
            else:
                route.continue_()

        page.route("**/api/drafts/*/turns", lose_ack)
        page.get_by_label("कीबोर्ड से वाक्य").fill("रसीद खोने पर भी एक ही लंबित वाक्य")
        page.get_by_role("button", name="पाठ सुनें", exact=True).click()
        expect(
            page.get_by_role("button", name="कनेक्शन फिर जोड़ें", exact=True)
        ).to_be_visible()
        page.reload()
        page.get_by_role("button", name="पिछला काम खोलें", exact=True).click()
        expect(page.locator("#proposal-text")).to_have_text(
            "रसीद खोने पर भी एक ही लंबित वाक्य"
        )
        expect(
            page.get_by_role("button", name="हाँ, स्वीकार करें", exact=True)
        ).to_be_disabled()
        assert len(lost) == 1
        browser.close()


@pytest.mark.browser
@pytest.mark.real_speech
def test_real_asr_through_audio_worklet_with_synthetic_microphone(tmp_path):
    """eSpeak file -> Chromium fake mic -> real capture/jobs/ASR -> pending -> save."""
    import io
    import wave
    import httpx
    from playwright.sync_api import sync_playwright, expect

    speech = os.getenv("SPEECH_URL", "http://speech:8001")
    if os.getenv("SYNTHETIC_WAV"):
        from pathlib import Path

        synthetic = Path(os.environ["SYNTHETIC_WAV"]).read_bytes()
    else:
        response = httpx.post(
            speech + "/synthesize", json={"text": "नदी के पास एक पेड़ है।"}, timeout=30
        )
        response.raise_for_status()
        synthetic = response.content
    with wave.open(io.BytesIO(synthetic), "rb") as source:
        rate = source.getframerate()
        data = source.readframes(source.getnframes())
    path = tmp_path / "synthetic-hindi.wav"
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(rate)
        output.writeframes(b"\0" * (rate * 2 * 5) + data + b"\0" * (rate * 2 * 8))
    with sync_playwright() as p:
        browser = p.chromium.launch(
            args=[
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
                "--use-file-for-fake-audio-capture=" + str(path) + "%noloop",
            ]
        )
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(os.getenv("APP_URL", "http://localhost:8080"))
        page.get_by_label("स्क्रीन रीडर से सुनें").check()
        page.get_by_role("button", name="शुरू करें", exact=True).click()
        page.get_by_role("button", name="2. रवि", exact=True).click()
        page.get_by_role(
            "button", name="1. हमारे आसपास का विज्ञान · संस्करण 1", exact=True
        ).click()
        page.get_by_role("button", name="रद्द करो", exact=True).click()
        expect(page.locator("#mode-label")).to_have_text("आपकी बारी")
        page.get_by_role("button", name="माइक खोलें", exact=True).click()
        expect(page.locator("#mode-label")).to_have_text("पहले सुनें", timeout=120000)
        recognised = page.locator("#proposal-text").inner_text()
        assert recognised.strip()
        assert page.get_by_role(
            "button", name="हाँ, स्वीकार करें", exact=True
        ).is_disabled()
        page.get_by_role("button", name="पढ़ लिया, जवाब दें", exact=True).click()
        page.get_by_role("button", name="हाँ, स्वीकार करें", exact=True).click()
        expect(page.locator("#answers")).to_contain_text(recognised)
        page.get_by_role("button", name="जमा करो", exact=True).click()
        page.get_by_role("button", name="पढ़ लिया, जवाब दें", exact=True).click()
        page.get_by_role("button", name="हाँ, स्वीकार करें", exact=True).click()
        expect(page.locator("#receipt")).to_be_visible()
        expect(page.locator("#receipt")).to_contain_text("AK-")
        import re

        receipt = re.search(
            r"AK-[A-F0-9]+", page.locator("#receipt").inner_text()
        ).group()
        page.goto(os.getenv("APP_URL", "http://localhost:8080") + "/teacher")
        page.get_by_label("टीचर पासवर्ड").fill("demo-kalam")
        page.get_by_role("button", name="लॉग इन", exact=True).click()
        page.get_by_role("link", name=re.compile(re.escape(receipt))).click()
        expect(page.locator(".answer").first).to_contain_text(recognised)
        print("SYNTHETIC microphone real ASR transcript:", recognised)
        assert not errors, errors
        browser.close()
