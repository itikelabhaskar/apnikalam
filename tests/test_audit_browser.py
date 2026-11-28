"""Controller and browser-storage regressions with isolated fixtures."""

from fastapi import HTTPException
from playwright.sync_api import expect

from test_audit import ready_audio
from test_review_browser import capture, enter, review_page as audit_page_fixture
from test_turns import done, turn

import pytest

pytestmark = pytest.mark.browser
review_page = audit_page_fixture


def set_recovery(page, d, job, binding, event=None):
    page.evaluate(
        """async ({d,job,binding,event})=>{
          const disk=await import('/storage.js');
          await disk.save({draftId:d.id,state:d,event,audio:{draftId:d.id,jobId:job,binding,blob:new Blob(['ready on server'])}});
        }""",
        {"d": d, "job": job, "binding": binding, "event": event},
    )
    page.reload()
    page.locator("#restore").click()
    expect(page.locator("#editor")).to_be_visible()


def test_reload_replays_no_unacknowledged_spoken_approval(review_page):
    page, _, store, _, _ = review_page
    d = store.draft("p1", "a1-v1")
    d = done(store, turn(store, d, "text", text="पिछली समीक्षा"))
    job, binding = ready_audio(store, d, "confirmation", "हाँ")
    event = {
        "eventId": "not-received",
        "expectedVersion": d["turnSeq"],
        "action": "apply_audio",
        "jobId": job,
        "recovered": False,
    }
    set_recovery(page, d, job, binding, event)
    expect(page.locator("#read-done")).to_be_enabled()
    expect(page.locator("#proposal-text")).to_have_text("पिछली समीक्षा")
    expect(page.locator("#answers")).to_be_empty()
    assert not store.job(d["id"], job)["applied"]


def test_reload_keeps_redictated_alternative_pending(review_page):
    page, _, store, _, _ = review_page
    d = store.draft("p1", "a1-v1")
    d = done(store, turn(store, d, "text", text="पहला उत्तर"))
    p = d["proposal"]
    d = turn(
        store, d, "confirm", proposalId=p["id"], replyNonce=p["replyNonce"], yes=False
    )
    job, binding = ready_audio(store, d, "dictation", "फिर लिखा उत्तर")
    set_recovery(page, d, job, binding)
    expect(page.locator("#proposal-text")).to_have_text("फिर लिखा उत्तर")
    expect(page.locator("#answers")).to_be_empty()
    assert store.get(d["id"])["proposal"]["raw"] == "फिर लिखा उत्तर"


def test_competing_tab_cannot_overwrite_someone_elses_durable_record(review_page):
    page, url, _, _, _ = review_page
    page.evaluate(
        """async()=>{const disk=await import('/storage.js');await disk.save({draftId:'first',audio:{jobId:'original'}})}"""
    )
    second = page.context.new_page()
    second.goto(url)
    try:
        result = second.evaluate(
            """async()=>{const disk=await import('/storage.js');
            try {await disk.save({draftId:'second',event:{eventId:'new'}}); return 'overwritten';}
            catch (e) {return e.name;}}"""
        )
        assert result == "OutboxBusy"
        assert (
            page.evaluate(
                "async()=> (await (await import('/storage.js')).read()).audio.jobId"
            )
            == "original"
        )
    finally:
        second.close()


def delay_write_ack(page, kind):
    page.evaluate(
        """(kind)=>{
      const requests=[];
      const put=IDBObjectStore.prototype.put;
      const complete=Object.getOwnPropertyDescriptor(IDBTransaction.prototype,'oncomplete');
      let hold=true;
      IDBObjectStore.prototype.put=function(value,...args){
        const result=put.call(this,value,...args);
        const matches = kind === 'event' ? value.event?.action === 'apply_audio' : value.audio?.blob;
        if(hold && matches){
          hold=false;
          const prior=complete.get.call(this.transaction);
          if(prior) complete.set.call(this.transaction,()=>requests.push(prior));
          else Object.defineProperty(this.transaction,'oncomplete',{
            set(fn){complete.set.call(this,()=>requests.push(fn));}});
        }
        return result;
      };
      window.delayedWrite=()=>requests.length;
      window.releaseWrite=()=>requests.splice(0).forEach(fn=>fn());
    }""",
        kind,
    )


def test_stop_while_wav_persistence_is_pending_cannot_start_upload(review_page):
    page, _, store, _, seen = review_page
    enter(page)
    delay_write_ack(page, "wav")
    seen_requests = []
    page.on(
        "request",
        lambda request: (
            seen_requests.append(request.method) if "/audio/" in request.url else None
        ),
    )
    capture(page)
    page.wait_for_function("()=>window.delayedWrite()===1")
    page.locator("#stop").click()
    page.wait_for_function(
        "async()=>!(await (await import('/storage.js')).read()).audio"
    )
    page.evaluate("()=>window.releaseWrite()")
    page.wait_for_timeout(400)
    assert seen_requests == ["DELETE"]
    assert seen == [] and not store.draft("p1", "a1-v1")["proposal"]


def test_voice_switch_opens_picker_without_sticky_action(review_page):
    page, _, store, queue, _ = review_page
    enter(page)
    queue.append("कलम, विद्यार्थी बदलो")
    capture(page)
    expect(page.locator("#picker-title")).to_have_text("Choose your name")
    expect(page.locator("#editor")).to_be_hidden()
    assert not store.draft("p1", "a1-v1").get("switch")


def test_focus_follows_pickers_and_disappearing_approval_controls(review_page):
    page, _, _, _, _ = review_page
    page.locator("#begin").click()
    expect(page.locator("#picker-title")).to_be_focused()
    page.locator("#choices button").first.click()
    expect(page.locator("#picker-title")).to_be_focused()
    page.locator("#choices button").first.click()
    expect(page.locator("#assignment-title")).to_be_focused()
    page.locator("#typed summary").click()
    page.locator("#typed-text").fill("मेरे अपने शब्द")
    page.locator("#text-form button").click()
    expect(page.locator("#read-done")).to_be_focused()
    page.locator("#read-done").press("Enter")
    expect(page.locator("#yes")).to_be_focused()
    page.locator("#yes").press("Enter")
    expect(page.locator("#answer-title")).to_be_focused()


def test_teacher_refresh_preserves_in_progress_version_and_roster(review_page):
    page, url, store, _, _ = review_page
    page.goto(url + "/teacher")
    page.locator("#password").fill("demo-kalam")
    page.locator("#login-form button").click()
    page.locator("#family").select_option("a1-v1")
    page.locator("#title").fill("संशोधित विज्ञान")
    page.locator('#pupils input[value="p2"]').uncheck()
    with page.expect_response("**/api/teacher/submissions"):
        page.locator("#refresh").click()
    expect(page.locator("#family")).to_have_value("a1-v1")
    expect(page.locator("#title")).to_have_value("संशोधित विज्ञान")
    expect(page.locator('#pupils input[value="p2"]')).not_to_be_checked()
    page.locator("#assignment-form").get_by_role(
        "button", name="Save new version"
    ).click()
    expect(page.locator("#message")).to_contain_text("Version 2")
    updated = [
        a for a in store.classroom()["assignments"] if a["title"] == "संशोधित विज्ञान"
    ]
    assert updated[0]["family"] == "a1" and updated[0]["pupils"] == ["p1"]


def test_readiness_recovers_after_initial_service_error(review_page):
    page, _, _, _, _ = review_page
    calls = []

    def first_error(route):
        calls.append(route.request.url)
        if len(calls) == 1:
            route.fulfill(
                json={
                    "recognition": {"state": "error"},
                    "synthesis": {"state": "error"},
                }
            )
        else:
            route.continue_()

    page.route("**/api/health", first_error)
    page.reload()
    expect(page.locator("#speech-retry")).to_be_visible()
    expect(page.locator("#speech-health")).to_contain_text("पहचान: तैयार", timeout=12000)
    expect(page.locator("#speech-retry")).to_be_hidden()


def test_temporary_recognition_failure_keeps_recording_for_reconnect(review_page):
    page, _, store, queue, seen = review_page
    enter(page)
    queue.extend([HTTPException(503, "model restarting"), "मूल रिकॉर्डिंग"])
    capture(page)
    expect(page.locator("#reconnect")).to_be_visible()
    assert page.evaluate(
        "async()=>Boolean((await (await import('/storage.js')).read()).audio)"
    )
    assert not store.draft("p1", "a1-v1")["proposal"]
    page.locator("#reconnect").click()
    expect(page.locator("#proposal-text")).to_have_text("मूल रिकॉर्डिंग")
    assert len(seen) == 2
    assert not store.draft("p1", "a1-v1")["sentences"]


def test_stop_before_audio_apply_is_sent_cannot_approve(review_page):
    page, _, store, queue, _ = review_page
    enter(page)
    page.locator("#typed summary").click()
    page.locator("#typed-text").fill("समीक्षा किया हुआ उत्तर")
    page.locator("#text-form button").click()
    page.locator("#read-done").click()
    expect(page.locator("#yes")).to_be_enabled()
    delay_write_ack(page, "event")
    applied = []
    page.on(
        "request",
        lambda request: (
            applied.append(request.url)
            if "/turns" in request.url
            and request.post_data_json.get("action") == "apply_audio"
            else None
        ),
    )
    queue.append("हाँ")
    capture(page)
    page.wait_for_function("()=>window.delayedWrite()===1")
    page.locator("#stop").click()
    page.wait_for_function(
        "async()=>!(await (await import('/storage.js')).read()).audio"
    )
    page.evaluate("()=>window.releaseWrite()")
    page.wait_for_function(
        "async()=>!(await (await import('/storage.js')).read()).event"
    )
    assert not applied and not store.draft("p1", "a1-v1")["sentences"]
    expect(page.locator("#proposal-text")).to_have_text("समीक्षा किया हुआ उत्तर")


def test_refused_typed_answer_remains_in_the_input_for_retry(review_page):
    page, _, _, _, _ = review_page
    enter(page)
    page.locator("#typed summary").click()
    page.locator("#typed-text").fill("पहला उत्तर")
    page.locator("#text-form button").click()
    expect(page.locator("#proposal-text")).to_have_text("पहला उत्तर")
    page.locator("#typed-text").fill("अगला अपना वाक्य")
    page.locator("#text-form button").click()
    expect(page.locator("#announcement")).to_contain_text("पहले लंबित वाक्य")
    expect(page.locator("#typed-text")).to_have_value("अगला अपना वाक्य")
    expect(page.locator("#proposal-text")).to_have_text("पहला उत्तर")


def test_keyboard_remains_usable_when_web_audio_is_unavailable(review_page):
    page, _, _, _, _ = review_page
    page.add_init_script(
        "Object.defineProperty(window, 'AudioContext', {value: undefined}); localStorage.removeItem('apni-narration');"
    )
    page.reload()
    page.locator("#begin").click()
    expect(page.locator("#picker")).to_be_visible()
    page.locator("#choices button").first.click()
    page.locator("#choices button").first.click()
    expect(page.locator("#sr-mode")).to_be_checked()
    page.locator("#typed summary").click()
    page.locator("#typed-text").fill("अपनी लिखावट")
    page.locator("#text-form button").click()
    page.locator("#read-done").click()
    page.locator("#yes").click()
    expect(page.locator("#answers")).to_contain_text("अपनी लिखावट")


def test_late_picker_selection_cannot_replace_the_newer_choice(review_page):
    page, _, _, _, _ = review_page
    page.locator("#begin").click()
    page.locator("#choices button").first.click()
    expect(page.locator("#picker-title")).to_have_text("Choose an assignment")
    held = []

    def pause_first(route):
        if not held:
            held.append(route)
        else:
            route.continue_()

    page.route("**/api/drafts", pause_first)
    page.locator("#choices button").first.click()
    for _ in range(50):
        if held:
            break
        page.wait_for_timeout(20)
    assert held
    page.locator("#choices button").nth(1).click()
    expect(page.locator("#assignment-title")).to_have_text("मेरे गाँव की बात")
    with page.expect_response("**/api/drafts"):
        held[0].continue_()
    page.wait_for_timeout(300)
    expect(page.locator("#assignment-title")).to_have_text("मेरे गाँव की बात")
