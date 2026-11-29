"""Regression fixtures for recovery, exact repair, storage and delivery."""

from urllib.parse import urlencode
import uuid

from fastapi.testclient import TestClient
import pytest

from server.db import Conflict, Store
from server.main import create_app
from server.words import ALPHABETS, compose, inspect_text
from test_speech import wav
from test_turns import approve, done, draft, turn

pytestmark = pytest.mark.readback_on


def ready_audio(store, d, purpose, text):
    job = str(uuid.uuid4())
    binding = {"purpose": purpose, "nonce": d["nonce"], "baseTurnSeq": d["turnSeq"]}
    store.upload(d["id"], job, binding, wav())
    store.finish_job(job, {"text": text, "raw": text})
    return job, binding


@pytest.mark.parametrize("deliver", [False, True])
def test_recovered_reply_can_find_an_ack_but_cannot_execute_a_missing_reply(
    tmp_path, deliver
):
    app = create_app(tmp_path / "reply.db")
    store = app.state.store
    d = turn(store, draft(store), "text", text="उत्तर")
    if deliver:
        d = turn(store, approve(store, d), "submit")
    d = done(store, d)
    job, _ = ready_audio(store, d, "confirmation", "हाँ")
    event = {
        "eventId": "unacknowledged",
        "expectedVersion": d["turnSeq"],
        "action": "apply_audio",
        "jobId": job,
        "recovered": False,
    }
    url = f"/api/drafts/{d['id']}/turns"
    with TestClient(app) as client:
        old = client.post(url + "?replayOnly=true", json=event)
        assert old.status_code == 409
        assert store.get(d["id"]) == d
        assert not store.job(d["id"], job)["applied"]
        assert client.post(url, json=event).status_code == 200
        replay = client.post(url + "?replayOnly=true", json=event)
        assert replay.status_code == 200 and replay.json()["replayed"]
        assert store.get(d["id"])["turnSeq"] == d["turnSeq"] + 1


def test_prior_recording_cannot_edit_an_identical_new_pending_proposal(tmp_path):
    store = Store(tmp_path / "scope.db")
    start = draft(store)

    def select(d):
        d = turn(store, d, "text", text="मेरे शब्द")
        d = turn(store, d, "choose_words")
        return turn(store, d, "select_range", first=1, last=1)

    older = select(start)
    job, _ = ready_audio(store, older, "replacement", "तुम्हारे")
    newer = select(turn(store, older, "cancel"))
    assert newer["proposal"]["id"] != older["proposal"]["id"]
    with pytest.raises(Conflict):
        turn(store, newer, "apply_audio", jobId=job, recovered=True)
    assert store.get(newer["id"]) == newer


def test_resume_preserves_spelling_letters_range_and_selected_literal(tmp_path):
    store = Store(tmp_path / "resume.db")
    d = approve(store, turn(store, draft(store), "text", text="नदी,\u00a0  किनारे"))
    d = turn(store, d, "choose_words")
    d = turn(store, d, "select_range", first=1, last=2)
    assert d["selection"]["literal"] == "नदी,\u00a0  किनारे"
    d = turn(store, d, "spell")
    d = turn(store, d, "spell_piece", number=ALPHABETS["letters"].index("क") + 1)
    resumed = turn(store, d, "resume")
    assert resumed["mode"] == "spelling" and resumed["pieces"] == ["क"]
    assert resumed["selection"] == d["selection"] and resumed["nonce"] != d["nonce"]
    assert any("देवनागरी अक्षर क" in s["text"] for s in resumed["speech"])
    repaired = approve(store, turn(store, resumed, "spell_done"))
    assert repaired["sentences"][0]["text"] == "क"


def test_duplicate_legacy_send_closes_only_the_exact_acknowledged_review(tmp_path):
    store = Store(tmp_path / "legacy.db")
    d = approve(store, turn(store, draft(store), "text", text="सहेजा गया"))
    reviewed = done(store, turn(store, d, "submit"))

    def request(d, event):
        return {
            "eventId": event,
            "expectedVersion": d["turnSeq"],
            "proposalId": d["proposal"]["id"],
            "replyNonce": d["proposal"]["replyNonce"],
            "contentRevision": d["contentRevision"],
        }

    receipt = store.submit(d["id"], "original", request(reviewed, "first"))
    newer = done(store, turn(store, store.get(d["id"]), "submit"))
    stale = store.submit(d["id"], "stale", request(reviewed, "stale"))
    assert stale == receipt and store.get(d["id"]) == newer
    assert store.submit(d["id"], "current", request(newer, "current")) == receipt
    final = store.get(d["id"])
    assert final["proposal"] is None and final["receipt"] == receipt
    assert final["turnSeq"] == newer["turnSeq"] + 1


def test_loanword_numbered_letters_and_operation_announcements(tmp_path):
    store = Store(tmp_path / "loan.db")
    for char, group in [("ऑ", "letters"), ("ॉ", "marks"), ("ॅ", "marks")]:
        assert char in ALPHABETS[group]
        assert "U+" not in inspect_text(char)
    assert compose(list("डॉक्टर")) == "डॉक्टर"
    d = approve(store, turn(store, draft(store), "text", text="डॉक्टर"))
    deleted = approve(store, turn(store, d, "delete"))
    assert "हटाया" in deleted["speech"][0]["text"]
    restored = approve(store, turn(store, deleted, "undo"))
    assert "वापस" in restored["speech"][0]["text"]


def test_long_unicode_inspection_is_bounded_and_complete(tmp_path):
    store = Store(tmp_path / "inspect.db")
    text = "\U0001fba9" * 500
    d = approve(store, turn(store, draft(store), "text", text=text))
    d = turn(store, d, "inspect")
    segments = [s["text"] for s in d["speech"]]
    assert max(map(len, segments)) <= 2000
    assert " ; ".join(segments) == inspect_text(text)


def test_teacher_picker_can_narrate_zero_tasks_without_failure(tmp_path, monkeypatch):
    import server.main as main
    import httpx

    spoken = []

    async def speech(self, url, json):
        spoken.append(json["text"])
        return httpx.Response(200, content=b"RIFF", request=httpx.Request("POST", url))

    monkeypatch.setattr(main.httpx.AsyncClient, "post", speech)
    app = create_app(tmp_path / "picker.db")
    pupil = app.state.store.pupil({"name": "अजय", "class": "9"})
    query = urlencode({"pupil": pupil["id"], "ids": ""})
    with TestClient(app) as client:
        response = client.get("/api/picker/read?" + query)
        assert response.status_code == 200 and response.content == b"RIFF"
    assert "कोई काम" in spoken[0]


def test_work_view_stays_light_and_event_history_preserves_legacy_replay(tmp_path):
    from server.turns import canonical

    app = create_app(tmp_path / "history.db")
    store = app.state.store
    d = draft(store)
    e = {"eventId": "legacy", "expectedVersion": d["turnSeq"], "action": "repeat"}
    legacy = store.turn(d["id"], e)
    with store.transaction() as c:
        c.execute(
            "UPDATE events SET response=? WHERE draft_id=? AND id=?",
            (canonical(legacy), d["id"], e["eventId"]),
        )
    assert store.turn(d["id"], e) == {**legacy, "replayed": True}
    d = legacy
    for n in range(20):
        d = approve(store, turn(store, d, "text", text=f"{n} " + "नदी की बात " * 30))
    with TestClient(app) as client:
        url = f"/api/drafts/{d['id']}"
        full = client.get(url)
        work = client.get(url, headers={"X-Draft-View": "work"})
        assert full.json()["revisions"] == d["revisions"]
        assert "revisions" not in work.json()
        assert work.json()["sentences"] == d["sentences"]
        persisted = client.post(
            url + "/turns",
            headers={"X-Draft-View": "work"},
            json={
                "eventId": "latest",
                "expectedVersion": d["turnSeq"],
                "action": "repeat",
            },
        )
        assert "revisions" not in persisted.json()
    with store.connection() as c:
        rows = c.execute("SELECT response FROM events ORDER BY rowid").fetchall()
    from zlib import decompress

    assert isinstance(rows[0]["response"], str)
    latest = rows[-1]["response"]
    assert len(latest) < len(decompress(latest)) / 10
    print(
        f"Work response {len(work.content):,} / {len(full.content):,} bytes. New event {len(latest):,} / {len(decompress(latest)):,} bytes."
    )
