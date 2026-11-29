"""Independent review regressions. No human speech or accessibility claims."""

import uuid
import pytest
from server.db import Store, Conflict
from server.words import command
from test_turns import draft, turn, done, approve
from test_speech import wav

pytestmark = pytest.mark.readback_on


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "review.db")


def spoken(store, d, text, purpose):
    job = str(uuid.uuid4())
    store.upload(
        d["id"],
        job,
        {"purpose": purpose, "nonce": d["nonce"], "baseTurnSeq": d["turnSeq"]},
        wav(),
    )
    store.finish_job(job, {"text": text, "raw": text})
    result = turn(store, d, "apply_audio", jobId=job)
    assert store.job(d["id"], job)["applied"]
    return result


def test_refused_spoken_menu_stays_usable_and_consumes_the_job(store):
    d = turn(store, draft(store), "text", text="भारत महान देश है")
    d = turn(store, d, "choose_words")
    before = d["proposal"]["text"]
    d = spoken(store, d, "गलत नंबर", "menu_reply")
    assert d["mode"] == "words" and d["proposal"]["text"] == before
    assert "नंबर समझ नहीं आया" in " ".join(x["text"] for x in d["speech"])
    d = spoken(store, d, "एक", "menu_reply")
    assert d["mode"] == "replacement"
    d = spoken(store, d, "कलम, सूची", "replacement")
    assert d["mode"] == "glossary"


def test_optional_wake_prefix_is_consistent_in_menus():
    for words in ["आगे", "रद्द करो", "पूरा"]:
        assert command("कलम, " + words, bare=True) == command(words, bare=True)


def test_failed_confirmation_audio_uses_the_existing_two_strikes_rule(store):
    d = done(store, turn(store, draft(store), "text", text="अभी लंबित"))
    d = turn(store, d, "input_failed")
    assert d["unknowns"] == 1 and not d["sentences"]
    d = turn(store, d, "input_failed")
    assert d["unknowns"] == 2 and d["replyPaused"] and not d["sentences"]


def test_unusable_upload_is_a_refusal_not_another_tabs_conflict(tmp_path):
    from fastapi.testclient import TestClient
    from server.main import create_app

    with TestClient(create_app(tmp_path / "upload.db")) as client:
        d = client.post(
            "/api/drafts", json={"pupilId": "p1", "assignmentId": "a1-v1"}
        ).json()
        result = client.put(
            f"/api/drafts/{d['id']}/audio/unusable",
            content=wav(amplitude=0),
            headers={
                "Content-Type": "audio/wav",
                "X-Purpose": "dictation",
                "X-Nonce": d["nonce"],
                "X-Turn-Seq": str(d["turnSeq"]),
            },
        )
        assert result.status_code == 422


def test_saved_repair_rejection_keeps_the_selected_span(store):
    d = approve(store, turn(store, draft(store), "text", text="भारत एक महान देश है"))
    d = turn(store, d, "choose_words")
    d = turn(store, d, "select_range", first=3, last=3)
    d = done(store, turn(store, d, "replace", text="बड़ा"))
    p = d["proposal"]
    d = turn(
        store, d, "confirm", proposalId=p["id"], replyNonce=p["replyNonce"], yes=False
    )
    assert d["mode"] == "replacement" and d["selection"]["first"] == 3
    d = approve(store, turn(store, d, "text", text="विशाल"))
    assert d["sentences"][0]["text"] == "भारत एक विशाल देश है"


def test_inspection_repeat_and_back_preserve_pending_content_and_menu_mode(store):
    d = turn(store, draft(store), "text", text="भारत एक महान देश है")
    d = turn(store, d, "choose_words")
    d = turn(store, d, "repeat")
    assert d["mode"] == "words"
    d = turn(store, d, "select_range", first=3, last=3)
    d = turn(store, d, "inspect")
    assert d["mode"] == "replacement"
    d = turn(store, d, "replace", text="विशाल")
    assert d["proposal"]["text"] == "भारत एक विशाल देश है"
    d = turn(store, d, "choose_words")
    d = turn(store, d, "back")
    assert d["proposal"]["text"] == "भारत एक विशाल देश है"
    assert d["mode"] == "reading_back"


def test_last_sentence_and_question_navigation_do_not_keep_an_old_target(store):
    d = approve(store, turn(store, draft(store), "text", text="पहला"))
    first = d["sentences"][0]["id"]
    d = turn(store, d, "choose_sentence")
    d = turn(store, d, "select_sentence", sentenceId=first)
    d = approve(store, turn(store, d, "text", text="दूसरा"))
    d = turn(store, d, "delete")
    assert d["proposal"]["targetId"] == d["sentences"][-1]["id"]
    d = turn(store, d, "cancel")
    d = turn(store, d, "choose_sentence")
    d = turn(store, d, "next_question")
    assert d["mode"] == "idle"
    assert turn(store, d, "text", text="नया उत्तर")["proposal"]["text"] == "नया उत्तर"


def test_interrupted_audio_cannot_be_rebound_to_a_new_question(store):
    d = draft(store)
    job = str(uuid.uuid4())
    binding = {"purpose": "dictation", "nonce": d["nonce"], "baseTurnSeq": d["turnSeq"]}
    store.upload(d["id"], job, binding, wav())
    store.interrupt_jobs()
    d = turn(store, d, "next_question")
    try:
        requeued = store.upload(d["id"], job, binding, wav())
    except Conflict:
        return
    assert requeued["question"] == 0
    store.finish_job(job, {"text": "पुराने प्रश्न का उत्तर", "raw": "पुराने प्रश्न का उत्तर"})
    with pytest.raises(Conflict):
        turn(store, d, "apply_audio", jobId=job, recovered=True)


def test_pupil_assignment_versions_have_a_current_choice_and_reachable_old_draft(store):
    draft(store)  # Old work starts while version 1 is current.
    newer = store.assignment(
        {
            "family": "a1",
            "title": "विज्ञान",
            "subject": "विज्ञान",
            "questions": [{"text": "नया प्रश्न"}],
            "pupils": ["p1"],
        }
    )
    ids = [a["id"] for a in store.classroom("p1")["assignments"]]
    assert newer["id"] in ids and "a1-v1" in ids
    assert ids.index(newer["id"]) < ids.index("a1-v1")
