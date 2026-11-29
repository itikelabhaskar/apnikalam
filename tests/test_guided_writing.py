"""Language is part of a turn's binding; approved text is always literal."""

import pytest
from fastapi.testclient import TestClient
from server.main import create_app
from server.db import Store, Conflict
from server.turns import interpret
from server.words import number
from test_turns import turn, approve
from test_turns import done

pytestmark = pytest.mark.readback_on


def test_direct_workspace_is_anonymous_english_and_reused(tmp_path):
    c = TestClient(create_app(tmp_path / "db"))
    response = c.post("/api/workspace", json={})
    assert response.status_code == 200
    d = response.json()
    assert d["language"] == "en" and d["anonymous"]
    assert "plants" in d["assignment"]["questions"][0]["text"]
    assert "name" not in response.headers.get("set-cookie", "").lower()
    assert c.post("/api/workspace", json={}).json()["id"] == d["id"]
    assert TestClient(c.app).post("/api/workspace", json={}).json()["id"] != d["id"]


def test_english_spoken_repair_and_exact_confirmation(tmp_path):
    store = Store(tmp_path / "db")
    d = store.workspace()
    assert interpret(d, "Kalam repair words", "dictation")["action"] == "choose_words"
    assert number("twenty five") == 25
    d = turn(store, d, "text", text="Plants use photo synthesis.")
    assert d["speech"][-1]["text"] == "Is this sentence correct? Say yes or no."
    assert "देवनागरी" not in str(d["speech"])
    d = approve(store, d)
    assert (
        interpret(d, "Kalam replace photo with photosynthesis", "dictation")["action"]
        == "one_replace_apply"
    )
    d = turn(store, d, "choose_words")
    assert interpret(d, "three to four", "menu_reply")["last"] == 4
    d = turn(store, d, "select_range", first=3, last=4)
    d = turn(store, d, "glossary")
    d = approve(store, turn(store, d, "glossary_pick", number=1))
    assert d["sentences"][0]["text"] == "Plants use photosynthesis."


def test_language_change_preserves_text_and_refuses_pending_turn(tmp_path):
    s = Store(tmp_path / "db")
    d = s.workspace()
    d = approve(s, turn(s, d, "text", text="My EXACT words: DNA, dna."))
    old = d["sentences"].copy()
    d = turn(s, d, "language", language="hi-Latn")
    assert d["sentences"] == old
    assert d["language"] == "hi-Latn"
    d = turn(s, d, "text", text="kya, kaha aur DNA")
    assert d["proposal"]["text"] == "kya, kaha aur DNA"
    with pytest.raises(Conflict):
        turn(s, d, "language", language="en")


def test_roman_hindi_is_proposed_after_commands_and_keeps_raw(tmp_path):
    s = Store(tmp_path / "db")
    d = turn(s, s.workspace(), "language", language="hi-Latn")
    assert interpret(d, "कलम शब्द चुनो", "dictation")["action"] == "choose_words"
    event = interpret(d, "क्या पौधे अपना खाना बनाते हैं? DNA", "dictation")
    assert event["text"] == "kya paudhe apna khana banate hain? DNA"
    assert event["raw"] == "क्या पौधे अपना खाना बनाते हैं? DNA"
    d = turn(s, d, **event)
    assert not d["sentences"]
    assert d["proposal"]["provenance"] == "romanized recognition"


def test_old_audio_cannot_cross_language_change(tmp_path):
    s = Store(tmp_path / "db")
    d = s.workspace()
    j = {
        "contentRevision": 0,
        "target": s.audio_target(d),
        "question": 0,
        "purpose": "dictation",
        "proposalId": None,
        "language": "en",
    }
    assert s.audio_matches(j, d)
    d = turn(s, d, "language", language="hi")
    assert not s.audio_matches(j, d)


def test_literal_prompt_words_are_never_translated(tmp_path):
    s = Store(tmp_path / "db")
    d = turn(s, s.workspace(), "text", text="क्या यह सही है?")
    assert d["proposal"]["text"] == "क्या यह सही है?"
    assert any(segment["text"] == "क्या यह सही है?" for segment in d["speech"])


def test_new_language_review_gets_its_own_exact_receipt(tmp_path):
    s = Store(tmp_path / "db")
    d = approve(s, turn(s, s.workspace(), "text", text="My answer."))
    d = done(s, turn(s, d, "submit"))
    d = turn(
        s,
        d,
        "confirm",
        proposalId=d["proposal"]["id"],
        replyNonce=d["proposal"]["replyNonce"],
        yes=True,
    )
    first = d["receipt"]
    d = turn(s, d, "language", language="hi")
    d = done(s, turn(s, d, "submit"))
    expected = d["proposal"]["snapshotHash"]
    d = turn(
        s,
        d,
        "confirm",
        proposalId=d["proposal"]["id"],
        replyNonce=d["proposal"]["replyNonce"],
        yes=True,
    )
    assert d["receipt"]["sha256"] == expected
    assert s.submission(first["id"]) == first


def test_roman_native_pronunciation_is_kept_separate_from_written_letters(tmp_path):
    s = Store(tmp_path / "db")
    d = turn(s, s.workspace(), "language", language="hi-Latn")
    assert d["speech"][-1]["language"] == "hi"
    assert "हरे पौधे" in d["speech"][-1]["spokenText"]
    event = interpret(d, "पौधे अपना खाना बनाते हैं।", "dictation")
    d = turn(s, d, **event)
    assert d["speech"][0]["text"] == "paudhe apna khana banate hain."
    assert d["speech"][0]["spokenText"] == "पौधे अपना खाना बनाते हैं।"
    assert d["speech"][0]["language"] == "hi"


def test_re_review_preserves_a_receipt_from_the_previous_snapshot_format(tmp_path):
    from server.db import canonical, digest

    s = Store(tmp_path / "db")
    d = approve(s, turn(s, s.draft("p1", "a1-v1"), "text", text="पुराना उत्तर।"))
    d = done(s, turn(s, d, "submit"))
    d = turn(
        s,
        d,
        "confirm",
        proposalId=d["proposal"]["id"],
        replyNonce=d["proposal"]["replyNonce"],
        yes=True,
    )
    old = d["receipt"]
    old["snapshot"].pop("language", None)
    for q in old["snapshot"]["questions"]:
        q.pop("spokenText", None)
        q.pop("speechLanguage", None)
    old["sha256"] = digest(old["snapshot"])
    d["receipt"] = old
    with s.transaction() as c:
        c.execute(
            "UPDATE submissions SET data=? WHERE id=?", (canonical(old), old["id"])
        )
        s._put(c, d)
    d = done(s, turn(s, d, "submit"))
    assert d["proposal"]["snapshotHash"] == old["sha256"]
    d = turn(
        s,
        d,
        "confirm",
        proposalId=d["proposal"]["id"],
        replyNonce=d["proposal"]["replyNonce"],
        yes=True,
    )
    assert d["receipt"] == old


def test_english_ranges_and_digit_inspection_preserve_exact_distinctions(tmp_path):
    from server.turns import range_reply
    from server.words import inspect_text

    assert range_reply("twenty-one") == (21, 21)
    assert range_reply("twenty-one to twenty-three") == (21, 23)
    assert inspect_text("1१", language="en") == "ASCII digit 1 ; Devanagari digit 1"
    s = Store(tmp_path / "db")
    d = turn(s, s.workspace(), "text", text="My words.")
    d = turn(s, d, "choose_words")
    with pytest.raises(Conflict):
        turn(s, d, "select_range", first=0, last=20)
