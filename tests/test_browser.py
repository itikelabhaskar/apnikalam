"""Actual hosted controller with per-request files, using isolated in-memory Blob CAS."""

import socket
import threading
import time
from contextlib import contextmanager
import uvicorn
from playwright.sync_api import sync_playwright, expect
from hosting.application import hosted_app
from test_hosting import MemoryStorage


def wait_record(page, condition):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        record = page.evaluate("async()=> (await (await import('/storage.js')).read())")
        if condition(record):
            return record
        page.wait_for_timeout(20)
    raise AssertionError("Browser recovery acknowledgement did not settle")


@contextmanager
def live(voice=None):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    server = uvicorn.Server(
        uvicorn.Config(hosted_app(MemoryStorage(),voice=voice), log_level="error")
    )
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.02)
    assert server.started
    try:
        yield "http://127.0.0.1:" + str(sock.getsockname()[1])
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        sock.close()


def test_browser_typed_repair_receipt_notes_export_and_isolation():
    with live() as base, sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context()
        page = context.new_page()
        spoken = []
        page.on(
            "request",
            lambda r: (
                spoken.append(r.url)
                if "/api/read/" in r.url or "/api/notice?" in r.url
                else None
            ),
        )
        page.goto(base)
        expect(page.locator("#editor")).to_be_visible()
        expect(page.locator("#mic")).to_be_disabled()
        expect(page.locator(".hosting-note")).to_contain_text(
            "Voice is being connected"
        )
        page.locator("#typed").evaluate("el=>el.open=true")
        page.locator("#typed-text").fill("Plants use light.")
        page.locator("#typed-submit").click()
        expect(page.locator("#answers")).to_contain_text("Plants use light.")
        page.locator("[data-command=choose_words]").click()
        page.locator("#menu-options button").nth(2).click()
        page.locator("#typed-text").fill("sunlight")
        page.locator("#typed-submit").click()
        expect(page.locator("#yes")).to_be_enabled()
        page.locator("#yes").click()
        expect(page.locator("#answers")).to_contain_text("Plants use sunlight.")
        page.locator("[data-command=submit]").click()
        page.locator("#yes").click()
        expect(page.locator("#receipt")).to_be_visible()
        rows = page.request.get(base + "/api/teacher/submissions").json()
        receipt = rows[0]
        assert (
            receipt["snapshot"]["questions"][0]["sentences"][0]["text"]
            == "Plants use sunlight."
        )
        page.goto(base + "/teacher/print/" + receipt["id"])
        expect(page.locator(".answer")).to_have_text("Plants use sunlight.")
        page.locator("#teacher-note-text").fill("Check the spelling carefully.")
        page.locator("#teacher-note-save").click()
        expect(page.locator("#teacher-note-status")).to_contain_text("saved")
        page.reload()
        expect(page.locator("#teacher-note-list")).to_contain_text(
            "Check the spelling carefully."
        )
        csv = page.request.get(base + "/api/teacher/gradebook.csv")
        assert csv.ok and "Plants use sunlight." in csv.text()
        another = browser.new_context().new_page()
        another.goto(base)
        expect(another.locator('#editor')).to_be_visible()
        assert another.request.get(base + "/api/teacher/submissions").json() == []
        assert another.request.get(base + "/teacher/print/" + receipt["id"]).status in [
            404,
            409,
        ]
        assert not spoken
        browser.close()


def test_browser_lost_ack_reload_recovers_single_draft_change():
    with live() as base, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(base)
        expect(page.locator("#editor")).to_be_visible()
        wait_record(
            page,
            lambda r: r.get("state", {}).get("turnSeq", 0) > 0 and not r.get("event"),
        )
        lost = []

        def drop_ack(route):
            data = route.request.post_data_json
            if data.get("action") == "text" and not lost:
                route.fetch()
                lost.append(True)
                route.abort("connectionfailed")
            else:
                route.continue_()

        page.route("**/turns", drop_ack)
        page.locator("#typed").evaluate("el=>el.open=true")
        page.locator("#typed-text").fill("Keep this only once.")
        page.locator("#typed-submit").click()
        expect(page.locator("#reconnect")).to_be_visible()
        page.reload()
        expect(page.locator("#restore")).to_be_visible()
        page.locator("#restore").click()
        expect(page.locator("#answers")).to_contain_text("Keep this only once.")
        wait_record(
            page,
            lambda r: (
                r.get("state", {}).get("contentRevision") == 1 and not r.get("event")
            ),
        )
        assert page.locator("#answers article").count() == 1
        state = page.evaluate(
            "async()=> (await (await import('/storage.js')).read()).state"
        )
        assert state["contentRevision"] == 1 and not state.get("receipt")
        browser.close()


def test_two_fresh_tabs_share_atomic_identity_before_cookie_ack():
    with live() as base, sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context()
        held = []
        context.route("**/api/host/session", lambda route: held.append(route))
        a = context.new_page()
        b = context.new_page()
        a.goto(base)
        b.goto(base)
        a.wait_for_function('()=>document.readyState==="complete"')
        for _ in range(50):
            if len(held) == 2:
                break
            a.wait_for_timeout(20)
        assert len(held) == 2
        assert (
            held[0].request.post_data_json["actor"]
            == held[1].request.post_data_json["actor"]
        )
        held[0].continue_()
        expect(a.locator("#editor")).to_be_visible()
        a.locator("#typed").evaluate("el=>el.open=true")
        a.locator("#typed-text").fill("First tab keeps its work.")
        a.locator("#typed-submit").click()
        expect(a.locator("#answers")).to_contain_text("First tab keeps its work.")
        d = a.evaluate("async()=> (await (await import('/storage.js')).read()).state")
        held[1].continue_()
        expect(b.locator("#editor")).to_be_visible()
        read = a.request.get(base + "/api/drafts/" + d["id"])
        assert (
            read.ok
            and read.json()["sentences"][0]["text"] == "First tab keeps its work."
        )
        browser.close()
