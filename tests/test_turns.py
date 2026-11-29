import uuid
import pytest
from server.db import Store, Conflict

pytestmark = pytest.mark.readback_on


def test_switch_is_not_a_persistent_navigation_flag(store):
    d = turn(store, draft(store), "switch")
    assert not store.get(d["id"]).get("switch")
    assert turn(store, d, "resume")["mode"] == "idle"


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "class.db")


def draft(store):
    return store.draft("p1", "a1-v1")


def turn(store, d, action, **kw):
    return store.turn(
        d["id"],
        {
            "eventId": str(uuid.uuid4()),
            "expectedVersion": d["turnSeq"],
            "action": action,
            **kw,
        },
    )


def done(store, d):
    p = d["proposal"]
    return turn(
        store, d, "readback_done", proposalId=p["id"], promptNonce=p["promptNonce"]
    )


def approve(store, d):
    d = done(store, d)
    return turn(
        store,
        d,
        "confirm",
        proposalId=d["proposal"]["id"],
        replyNonce=d["proposal"]["replyNonce"],
        yes=True,
    )


def test_pending_fresh_readback_resume_and_literal(store):
    d = turn(store, draft(store), "text", text="हाँ कलम से लिखा")
    assert not d["sentences"] and d["contentRevision"] == 0
    with pytest.raises(Conflict):
        turn(store, d, "confirm", yes=True)
    d = done(store, d)
    old = d["proposal"].copy()
    d = turn(store, d, "resume")
    with pytest.raises(Conflict):
        turn(
            store,
            d,
            "confirm",
            proposalId=old["id"],
            replyNonce=old["replyNonce"],
            yes=True,
        )
    d = approve(store, d)
    assert d["sentences"][0]["text"] == "हाँ कलम से लिखा"
    assert d["contentRevision"] == 1


def test_repair_reject_scope_delete_and_undo(store):
    d = turn(store, draft(store), "text", text="नदी नदी photo synthesis")
    d = done(store, d)
    d = turn(
        store,
        d,
        "confirm",
        proposalId=d["proposal"]["id"],
        replyNonce=d["proposal"]["replyNonce"],
        yes=False,
    )
    d = turn(store, d, "choose_words")
    d = turn(store, d, "select_range", first=3, last=4)
    d = turn(store, d, "replace", text="Photosynthesis")
    assert d["proposal"]["text"] == "नदी नदी Photosynthesis"
    d = approve(store, d)
    assert len(d["sentences"]) == 1
    d = turn(store, d, "delete")
    assert len(d["sentences"]) == 1
    d = approve(store, d)
    assert not d["sentences"]
    d = approve(store, turn(store, d, "undo"))
    assert d["sentences"][0]["text"] == "नदी नदी Photosynthesis"
    other = store.draft("p2", "a1-v1")
    with pytest.raises(Conflict):
        turn(store, other, "select_sentence", sentenceId=d["sentences"][0]["id"])


def test_atomic_idempotency_and_frozen_receipt(store):
    d = draft(store)
    event = {
        "eventId": "lost-ack",
        "expectedVersion": d["turnSeq"],
        "action": "text",
        "text": "मेरी गलत वर्तनी PhOtO",
    }
    d = store.turn(d["id"], event)
    assert store.turn(d["id"], event)["replayed"]
    with pytest.raises(Conflict):
        store.turn(d["id"], {**event, "text": "changed"})
    d = approve(store, d)
    d = turn(store, d, "submit")
    snapshot = d["proposal"]["snapshot"]
    d = done(store, d)
    args = {
        "eventId": "send1",
        "expectedVersion": d["turnSeq"],
        "proposalId": d["proposal"]["id"],
        "replyNonce": d["proposal"]["replyNonce"],
        "contentRevision": d["contentRevision"],
    }
    receipt = store.submit(d["id"], "s1", args)
    assert store.submit(d["id"], "s1", args)["receipt"] == receipt["receipt"]
    assert (
        store.submit(d["id"], "s2", {**args, "eventId": "send2"})["receipt"]
        == receipt["receipt"]
    )
    assert store.submission(receipt["id"])["snapshot"] == snapshot
    d = store.get(d["id"])
    d = turn(store, d, "text", text="नई बात")
    d = approve(store, d)
    assert d["receipt"] is None
    assert store.submission(receipt["id"])["snapshot"] == snapshot
    assert Store(store.path).submission(receipt["id"])["snapshot"] == snapshot


def test_assignment_version_and_question_navigation(store):
    d = draft(store)
    a = store.assignment(
        {
            "title": "विज्ञान नया",
            "subject": "विज्ञान",
            "questions": [
                {
                    "text": "नया प्रश्न",
                    "glossary": [{"literal": "DNA", "label": "अंग्रेज़ी बड़े अक्षर DNA"}],
                }
            ],
            "pupils": ["p1"],
            "family": "a1",
        }
    )
    assert a["id"] != d["assignment"]["id"]
    assert store.get(d["id"])["assignment"]["questions"][0]["text"] != "नया प्रश्न"
    d = turn(store, d, "next_question")
    assert d["question"] == 1
    d = turn(store, d, "text", text="लंबित")
    with pytest.raises(Conflict):
        turn(store, d, "previous_question")


def test_rejected_saved_edit_retries_the_same_span_and_invalid_confirm(store):
    d = draft(store)
    with pytest.raises(Conflict):
        turn(store, d, "confirm", yes=True)
    d = approve(store, turn(store, d, "text", text="पुराना वाक्य"))
    original = d["sentences"][0]["id"]
    d = turn(store, d, "choose_words")
    d = turn(store, d, "select_range", first=1, last=1)
    d = done(store, turn(store, d, "replace", text="नया"))
    d = turn(
        store,
        d,
        "confirm",
        proposalId=d["proposal"]["id"],
        replyNonce=d["proposal"]["replyNonce"],
        yes=False,
    )
    d = approve(store, turn(store, d, "text", text="सही"))
    assert len(d["sentences"]) == 1 and d["sentences"][0]["id"] == original
    assert d["sentences"][0]["text"] == "सही वाक्य"


def test_lexical_distinctions_and_ambiguous_duplicate(store):
    from server.turns import interpret

    d = approve(store, turn(store, draft(store), "text", text="हंस हँस क़लम कलम नदी नदी"))
    e = interpret(d, "कलम पिछले वाक्य में हंस की जगह पक्षी लिखो", "dictation")
    assert e["state"]["proposal"]["text"] == "पक्षी हँस क़लम कलम नदी नदी"
    assert (
        interpret(d, "कलम पिछले वाक्य में नदी की जगह जल लिखो", "dictation")["action"]
        == "choose_words"
    )


def test_competing_tabs_and_unknown_replies_pause(store):
    d = turn(store, draft(store), "text", text="नदी")
    d = done(store, d)
    stale = d.copy()
    for _ in range(2):
        d = turn(
            store,
            d,
            "confirm",
            proposalId=d["proposal"]["id"],
            replyNonce=d["proposal"]["replyNonce"],
            yes=None,
        )
    assert d["replyPaused"] and not d["sentences"]
    with pytest.raises(Conflict):
        turn(
            store,
            stale,
            "confirm",
            proposalId=stale["proposal"]["id"],
            replyNonce=stale["proposal"]["replyNonce"],
            yes=True,
        )


def test_undo_announces_actual_question_and_sentence(store):
    d = turn(store, draft(store), "next_question")
    d = approve(store, turn(store, d, "text", text="पानी पीते हैं"))
    d = turn(store, d, "previous_question")
    d = turn(store, d, "undo")
    narration = " ".join(s["text"] for s in d["speech"])
    assert "प्रश्न 2" in narration and "वाक्य 1" in narration
    assert (
        "पानी पीते हैं" in narration
        and "targetId" not in narration
        and '"question"' not in narration
    )


def test_large_review_segments_keep_every_literal_bounded(store):
    from server.turns import reduce

    d = draft(store)
    text = "क" * 500
    d["sentences"] = [{"id": str(i), "question": 0, "text": text} for i in range(45)]
    d = reduce(d, {"action": "submit"})
    assert all(len(s["text"]) <= 1500 for s in d["speech"])
    assert sum(s["text"] == text for s in d["speech"]) == 45


def test_spoken_spelling_aliases_and_logical_order(store):
    from server.turns import interpret

    d = turn(store, draft(store), "text", text="नया पानी")
    d = turn(store, d, "choose_words")
    d = turn(store, d, "select_range", first=2, last=2)
    d = turn(store, d, "spell")
    for reply in ["na", "da"]:
        d = turn(store, d, **interpret(d, reply, "menu_reply"))
    d = turn(store, d, "spell_marks")
    d = turn(store, d, **interpret(d, "badi ee ki matra", "menu_reply"))
    d = turn(store, d, "spell_done")
    assert d["proposal"]["text"] == "नया नदी"


def test_repair_rejection_restores_base_and_saved_nonlast_target(store):
    d = turn(store, draft(store), "text", text="नदी के पास")
    d = turn(store, d, "choose_words")
    d = turn(store, d, "select_range", first=1, last=1)
    d = done(store, turn(store, d, "replace", text="जल"))
    d = turn(
        store,
        d,
        "confirm",
        proposalId=d["proposal"]["id"],
        replyNonce=d["proposal"]["replyNonce"],
        yes=False,
    )
    assert d["proposal"]["text"] == "नदी के पास" and not d["sentences"]
    d = approve(store, d)
    first = d["sentences"][0]["id"]
    d = approve(store, turn(store, d, "text", text="दूसरा वाक्य"))
    d = turn(store, d, "choose_sentence")
    d = turn(store, d, "select_sentence", sentenceId=first)
    d = turn(store, d, "choose_words")
    d = turn(store, d, "select_range", first=1, last=1)
    d = approve(store, turn(store, d, "replace", text="नदियाँ"))
    assert [s["text"] for s in d["sentences"]] == ["नदियाँ के पास", "दूसरा वाक्य"]


def test_range_announces_internal_spaces_and_punctuation(store):
    d = turn(store, draft(store), "text", text="(नदी,  नदी)")
    d = turn(store, d, "choose_words")
    d = turn(store, d, "select_range", first=1, last=2)
    speech = " ".join(s["text"] for s in d["speech"])
    assert "अल्प विराम" in speech and "खाली जगह" in speech


@pytest.mark.parametrize("action", ["inspect", "help", "read_question"])
def test_auxiliary_audio_cannot_complete_original_readback(store, action):
    d = turn(store, draft(store), "text", text="मेरे अपने शब्द")
    old = d["proposal"].copy()
    d = turn(store, d, action)
    assert (
        d["mode"] == "reading_back"
        and d["proposal"]["promptNonce"] != old["promptNonce"]
    )
    assert any(s["text"] == "मेरे अपने शब्द" for s in d["speech"])
    assert d["speech"][-1]["text"] == "क्या यह सही है?"
    with pytest.raises(Conflict):
        turn(
            store,
            d,
            "readback_done",
            proposalId=old["id"],
            promptNonce=old["promptNonce"],
        )
