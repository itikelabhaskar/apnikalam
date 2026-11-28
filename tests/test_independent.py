"""Independent-review regressions in disposable stores and browser contexts.

Controlled response/recognition delivery tests ownership, not human speech.
"""

from uuid import uuid4
import pytest
from playwright.sync_api import expect
from server.db import Store
from server.turns import Conflict
from test_review_browser import (
    review_page as independent_page_fixture,
    enter,
    narration,
    capture,
    outbox_clear,
)

review_page = independent_page_fixture


def hold(page, glob, method):
    held = []

    def router(route):
        if route.request.method == method and (not held):
            held.append(route)
        else:
            route.continue_()

    page.route(glob, router)
    return held


def draft_from_disk(page, store):
    draft_id = page.evaluate(
        "async () => (await (await import('/storage.js')).read()).draftId"
    )
    return store.get(draft_id)


def typed(page, text):
    page.locator("#typed").evaluate("(node) => { node.open = true; }")
    page.locator("#typed-text").fill(text)
    page.locator("#text-form button").click()


@pytest.mark.browser
def test_late_text_turn_reconciles_without_audio_after_stop(review_page):
    page, _, store, _, _ = review_page
    enter(page)
    expect(page.locator("#assignment-title")).to_be_focused()
    page.wait_for_function(
        "async()=>!(await (await import('/storage.js')).read()).event"
    )
    narration(page)
    held = hold(page, "**/api/drafts/*/turns", "POST")
    seen_reads = []
    page.on(
        "request", lambda r: seen_reads.append(r.url) if "/api/read/" in r.url else None
    )
    typed(page, "नदी के पास पेड़ है।")
    page.wait_for_timeout(200)
    assert len(held) == 1
    payload = held[0].request.post_data_json
    assert payload["action"] == "text"
    page.locator("#stop").click()
    expect(page.locator("#audio-status")).to_contain_text("रोक दिया")
    assert seen_reads == []
    held[0].continue_()
    page.wait_for_function("() => !document.querySelector('#proposal').hidden")
    page.wait_for_timeout(200)
    assert seen_reads == []
    d = draft_from_disk(page, store)
    assert d["contentRevision"] == 0


@pytest.mark.browser
def test_processing_cue_stops_synchronously(review_page):
    page, _, store, _, _ = review_page
    enter(page)
    page.evaluate(
        "() => {\n      window.cues = [];\n      const start = OscillatorNode.prototype.start;\n      OscillatorNode.prototype.start = function(...args) {\n        window.cues.push(this.frequency.value);\n        return start.apply(this, args);\n      };\n    }"
    )
    held = hold(page, "**/api/drafts/*/audio/*", "PUT")
    capture(page)
    page.wait_for_timeout(300)
    assert len(held) == 1
    page.locator("#stop").click()
    outbox_clear(page)
    before = page.evaluate("window.cues.filter(x => x === 550).length")
    page.wait_for_timeout(3300)
    after = page.evaluate("window.cues.filter(x => x === 550).length")
    assert after == before
    held[0].continue_()
    page.wait_for_timeout(300)
    d = draft_from_disk(page, store)
    job_id = held[0].request.url.rsplit("/", 1)[-1]
    assert store.job(d["id"], job_id)["status"] == "cancelled"
    assert not d["sentences"]


@pytest.mark.browser
def test_late_picker_failure_cannot_interrupt_new_editor(review_page):
    page, _, store, _, _ = review_page
    enter_pupil = page.get_by_role("button", name="1. आशा", exact=True)
    page.locator("#begin").click()
    enter_pupil.click()
    choices = page.locator("#choices button")
    expect(choices.nth(1)).to_be_visible()
    assert choices.count() >= 2
    held = hold(page, "**/api/drafts", "POST")
    choices.nth(0).click()
    choices.nth(1).click()
    expect(page.locator("#editor")).to_be_visible()
    page.wait_for_function(
        "async()=>!(await (await import('/storage.js')).read()).event"
    )
    d = draft_from_disk(page, store)
    assert d["assignment"]["id"] != held[0].request.post_data_json["assignmentId"]
    held[0].fulfill(status=503, json={"detail": "Superseded first assignment failed"})
    page.wait_for_timeout(200)
    expect(page.locator("#notice")).not_to_contain_text(
        "Superseded first assignment failed"
    )
    assert d["assignment"]["title"] == page.locator("#assignment-title").text_content()


@pytest.mark.browser
def test_recovered_reply_cancels_without_waiting_for_recognizer(review_page):
    from fastapi import HTTPException

    page, _, store, transcripts, requests = review_page
    enter(page)
    typed(page, "नदी बहती है।")
    page.locator("#read-done").click()
    expect(page.locator("#yes")).to_be_enabled()
    transcripts.extend(
        [HTTPException(503, "Disconnected"), HTTPException(503, "Still disconnected")]
    )
    capture(page)
    expect(page.locator("#reconnect")).to_be_visible()
    before = draft_from_disk(page, store)
    assert before["mode"] == "awaiting_reply"
    old = page.evaluate(
        "async () => (await (await import('/storage.js')).read()).audio.jobId"
    )
    assert store.job(before["id"], old)["status"] == "interrupted"
    page.reload()
    page.locator("#restore").click()
    expect(page.locator("#read-done")).to_be_visible()
    expect(page.locator("#read-done")).to_be_enabled()
    expect(page.locator("#reconnect")).to_be_hidden()
    expect(page.locator("#yes")).to_be_disabled()
    assert len(requests) == 1
    assert store.job(before["id"], old)["status"] == "cancelled"
    outbox_clear(page)
    assert store.get(before["id"])["contentRevision"] == 0
    page.locator("#read-done").click()
    page.locator("#yes").click()
    expect(page.locator("#answers")).to_contain_text("नदी बहती है।")


@pytest.mark.browser
def test_teacher_late_refresh_cannot_reopen_logged_out_desk(review_page):
    pupil, url, _, _, _ = review_page
    page = pupil.context.new_page()
    page.goto(url + "/teacher")
    page.locator("#password").fill("demo-kalam")
    page.locator("#login-form button").click()
    expect(page.locator("#desk")).to_be_visible()
    held = hold(page, "**/api/teacher/submissions", "GET")
    page.locator("#refresh").click()
    page.wait_for_timeout(200)
    assert len(held) == 1
    response = held[0].fetch()
    assert response.status == 200
    page.locator("#logout").click()
    expect(page.locator("#login")).to_be_visible()
    check = page.request.get(url + "/api/teacher/submissions")
    assert check.status == 401
    held[0].fulfill(response=response)
    page.wait_for_timeout(200)
    expect(page.locator("#desk")).to_be_hidden()
    expect(page.locator("#login")).to_be_visible()
    expect(page.locator("#password")).to_be_focused()


def test_latest_roster_controls_new_drafts_but_retains_started_work(tmp_path):
    store = Store(tmp_path / "class.db")
    cl = store.classroom()
    removed, retained = [p["id"] for p in cl["pupils"][:2]]
    v1 = store.assignment(
        {
            "title": "प्रयोग",
            "subject": "विज्ञान",
            "questions": [{"text": "पुराना प्रश्न"}],
            "pupils": [removed, retained],
        }
    )
    v2 = store.assignment(
        {
            "family": v1["family"],
            "title": v1["title"],
            "subject": v1["subject"],
            "questions": [{"text": "नया प्रश्न"}],
            "pupils": [retained],
        }
    )
    with store.connection() as c:
        assert c.execute("SELECT count(*) FROM drafts").fetchone()[0] == 0

    def versions(p):
        return [
            a["version"]
            for a in store.classroom(p)["assignments"]
            if a["family"] == v1["family"]
        ]

    assert versions(removed) == []
    assert versions(retained) == [2]
    with pytest.raises(Conflict):
        store.draft(removed, v1["id"])
    assert store.draft(retained, v2["id"])["assignment"]["id"] == v2["id"]
    started = store.draft("p1", "a1-v1")
    original = started["assignment"]
    store.assignment({**original, "pupils": [retained]})
    assert store.draft("p1", "a1-v1")["id"] == started["id"]
    assert "a1-v1" in [a["id"] for a in store.classroom("p1")["assignments"]]


@pytest.mark.browser
def test_keyless_entry_does_not_request_unused_microphone_permission(review_page):
    page, _, _, _, _ = review_page
    page.route(
        "**/api/health",
        lambda r: r.fulfill(
            json={"recognition": {"state": "error"}, "synthesis": {"state": "ready"}}
        ),
    )
    page.reload()
    expect(page.locator("#speech-health")).to_contain_text("उपलब्ध नहीं")
    assert page.locator("#sr-mode").is_checked()
    page.evaluate(
        "() => {window.micRequests=0;navigator.mediaDevices.getUserMedia = () => {window.micRequests++;return new Promise(()=>{});};}"
    )
    page.locator("#begin").click()
    expect(page.locator("#picker")).to_be_visible()
    assert page.evaluate("window.micRequests") == 0
    expect(page.locator("#picker-listen")).to_be_disabled()
    page.get_by_role("button", name="1. आशा", exact=True).click()
    page.locator("#choices button").first.click()
    expect(page.locator("#editor")).to_be_visible()
    typed(page, "कीबोर्ड काम करता है।")
    page.locator("#read-done").click()
    page.locator("#yes").click()
    expect(page.locator("#answers")).to_contain_text("कीबोर्ड काम करता है।")


@pytest.mark.browser
def test_stale_picker_disconnect_cannot_block_valid_editor(review_page):
    page, _, store, _, _ = review_page
    page.locator("#begin").click()
    page.get_by_role("button", name="1. आशा", exact=True).click()
    choices = page.locator("#choices button")
    expect(choices.nth(1)).to_be_visible()
    assert choices.count() >= 2
    held = hold(page, "**/api/drafts", "POST")
    choices.nth(0).click()
    choices.nth(1).click()
    expect(page.locator("#editor")).to_be_visible()
    page.wait_for_function(
        "async()=>!(await (await import('/storage.js')).read()).event"
    )
    held[0].abort("failed")
    page.wait_for_timeout(200)
    expect(page.locator("#reconnect")).to_be_hidden()
    typed(page, "नई क्रिया")
    expect(page.locator("#proposal-text")).to_contain_text("नई क्रिया")


@pytest.mark.browser
def test_voice_start_keeps_choices_usable_while_permission_waits(review_page):
    page, _, _, _, _ = review_page
    narration(page)
    page.evaluate("""() => {
      window.micRequests=0;
      navigator.mediaDevices.getUserMedia=()=>{
        window.micRequests++;return new Promise(()=>{});
      };
    }""")
    page.locator("#begin").click()
    expect(page.locator("#picker")).to_be_visible()
    page.wait_for_function("window.micRequests===1")
    page.get_by_label("Use screen reader").check()
    page.get_by_role("button", name="1. आशा", exact=True).click()
    page.locator("#choices button").first.click()
    expect(page.locator("#editor")).to_be_visible()
    typed(page, "बिना माइक अनुमति के अपना उत्तर।")
    page.locator("#read-done").click()
    page.locator("#yes").click()
    expect(page.locator("#answers")).to_contain_text("बिना माइक अनुमति के अपना उत्तर।")


def test_internal_turn_action_is_rejected_for_direct_requests(tmp_path):
    from fastapi.testclient import TestClient
    from server.main import create_app

    app = create_app(tmp_path / "class.db")
    with TestClient(app, raise_server_exceptions=False) as client:
        cl = client.get("/api/classroom").json()
        d = client.post(
            "/api/drafts",
            json={
                "pupilId": cl["pupils"][0]["id"],
                "assignmentId": cl["assignments"][0]["id"],
            },
        ).json()
        path = f"/api/drafts/{d['id']}/turns"
        event = {"eventId": str(uuid4()), "expectedVersion": d["turnSeq"]}
        internal = client.post(path, json={**event, "action": "one_replace_apply"})
        unknown = client.post(path, json={**event, "action": "not_a_turn"})
        assert internal.status_code == 422
        injected = client.post(
            path,
            json={
                **event,
                "action": "one_replace_apply",
                "state": {**d, "contentRevision": 99},
            },
        )
        assert injected.status_code == 422
        assert unknown.status_code == 422
        assert client.get(f"/api/drafts/{d['id']}").json()["turnSeq"] == d["turnSeq"]


@pytest.mark.browser
def test_previous_owner_cannot_restore_its_pointer_after_takeover(review_page):
    a, url, store, transcripts, _ = review_page
    enter(a)
    first = draft_from_disk(a, store)
    held = hold(a, "**/api/drafts/*/audio/*", "PUT")
    capture(a)
    a.wait_for_timeout(150)
    assert len(held) == 1
    transcripts.append("नदी बहती है।")
    b = a.context.new_page()
    b.goto(url)
    b.locator("#restore").click()
    expect(b.locator("#read-done")).to_be_visible()
    expect(b.locator("#reconnect")).to_be_hidden()
    b.get_by_role("button", name="Cancel change", exact=True).click()
    expect(b.locator("#proposal")).to_be_hidden()
    b.locator("[data-action=switch]").click()
    b.get_by_role("button", name="1. आशा", exact=True).click()
    b.locator("#choices button").nth(1).click()
    expect(b.locator("#editor")).to_be_visible()
    b.wait_for_function("async()=>!(await (await import('/storage.js')).read()).event")
    second = draft_from_disk(b, store)
    assert first["id"] != second["id"]
    held[0].continue_()
    a.wait_for_timeout(300)
    assert draft_from_disk(b, store)["id"] == second["id"]
    assert (
        b.locator("#assignment-title").text_content() == second["assignment"]["title"]
    )
    b.reload()
    b.locator("#restore").click()
    expect(b.locator("#assignment-title")).to_have_text(second["assignment"]["title"])
