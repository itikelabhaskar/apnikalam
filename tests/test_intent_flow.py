"""Observed command mishearing and the explicit draft/review/send contracts."""

import pytest
from server.db import Store, Conflict
from server.turns import interpret
from server.words import command
from test_turns import turn


@pytest.mark.parametrize(
    "phrase",
    [
        "Kalam review assignment",
        "column review assignment",
        "CalM review assignment.",
        "review the assignment",
        "please review my assignment",
        "I'm done",
        "go to the next question",
        "Send a teacher.",
    ],
)
def test_whole_spoken_intents_are_commands(phrase):
    assert command(phrase, bare=True) is not None


def test_default_dictation_is_draft_only_without_repetition(tmp_path):
    s = Store(tmp_path / "db")
    d = s.workspace()
    assert d.get("readbackEnabled", False) is False
    d = turn(s, d, **interpret(d, "It uses photosynthesis.", "dictation"))
    assert d["sentences"][0]["text"] == "It uses photosynthesis."
    assert d["proposal"] is None and d["mode"] == "idle"
    assert not s.submissions()
    assert all("It uses photosynthesis." not in x["text"] for x in d["speech"])
    d = turn(s, d, **interpret(d, "column review assignment", "dictation"))
    assert len(d["sentences"]) == 1
    assert d["proposal"]["kind"] == "submit" and d["mode"] == "awaiting_reply"
    expected = d["proposal"]["snapshotHash"]
    d = turn(s, d, **interpret(d, "send to teacher", "confirmation"))
    assert d["receipt"]["sha256"] == expected
    assert (
        s.submissions()[0]["snapshot"]["questions"][0]["sentences"][0]["text"]
        == "It uses photosynthesis."
    )


def test_next_question_and_last_question_progress(tmp_path):
    s = Store(tmp_path / "db")
    a = s.assignment(
        {
            "title": "Science",
            "subject": "Science",
            "pupils": ["p1"],
            "questions": [{"text": "First question?"}, {"text": "Second question?"}],
        }
    )
    d = s.draft("p1", a["id"])
    d = turn(s, d, "text", text="My first answer.")
    d = turn(s, d, **interpret(d, "next question", "dictation"))
    assert d["question"] == 1
    d = turn(s, d, "text", text="My second answer.")
    d = turn(s, d, **interpret(d, "I'm done", "dictation"))
    assert d["proposal"]["kind"] == "submit"
    assert len(d["sentences"]) == 2


def test_readback_can_be_enabled_and_keeps_approval_barrier(tmp_path):
    s = Store(tmp_path / "db")
    d = turn(s, s.workspace(), "readback_setting", enabled=True)
    d = turn(s, d, "text", text="Exact answer.")
    assert not d["sentences"] and d["mode"] == "reading_back"
    assert any(x["text"] == "Exact answer." for x in d["speech"])
    with pytest.raises(Conflict):
        turn(s, d, "confirm", proposalId=d["proposal"]["id"], replyNonce=None, yes=True)


def test_unknown_command_like_text_is_not_homework(tmp_path):
    s = Store(tmp_path / "db")
    d = s.workspace()
    e = interpret(d, "Kalam review the thing", "dictation")
    d = turn(s, d, **e)
    assert not d["sentences"] and d["proposal"] is None
    answer = "Plants grow in a column of cells."
    assert interpret(d, answer, "dictation")["text"] == answer
    answer = "Calm water reflects light."
    assert interpret(d, answer, "dictation")["text"] == answer


def test_inline_remove_is_undoable_and_receipts_stay_frozen(tmp_path):
    s = Store(tmp_path / "db")
    d = turn(s, s.workspace(), "text", text="My answer.")
    original = d["sentences"][0]
    d = turn(s, d, "remove_sentence", sentenceId=original["id"])
    assert not d["sentences"]
    d = turn(s, d, "undo")
    assert d["sentences"] == [original]


def test_retained_recording_blocks_readback_changes_and_commands_do_not_replay(
    tmp_path,
):
    from test_speech import wav

    s = Store(tmp_path / "db")
    d = s.workspace()
    binding = {"purpose": "dictation", "nonce": d["nonce"], "baseTurnSeq": d["turnSeq"]}
    s.upload(d["id"], "retained", binding, wav())
    s.interrupt_jobs()
    with pytest.raises(Conflict):
        turn(s, d, "readback_setting", enabled=True)
    s.upload(d["id"], "retained", binding, wav())
    s.finish_job(
        "retained",
        {"text": "column review assignment", "raw": "column review assignment"},
    )
    d = turn(s, d, "apply_audio", jobId="retained", recovered=True)
    assert not d["sentences"] and d["proposal"] is None


def test_recovered_proposal_back_retains_optional_readback_and_fresh_reply(tmp_path):
    s = Store(tmp_path / "db")
    d = turn(
        s, s.workspace(), "text", text="Retained words.", provenance="recovered audio"
    )
    assert not d["sentences"] and d["mode"] == "awaiting_reply"
    previous = d["proposal"]["replyNonce"]
    d = turn(s, d, "back")
    assert d["mode"] == "awaiting_reply"
    assert d["proposal"]["replyNonce"] and d["proposal"]["replyNonce"] != previous
    assert all(x["text"] != "Retained words." for x in d["speech"])


def test_bad_provenance_is_refused_without_changing_the_draft(tmp_path):
    s = Store(tmp_path / "db")
    d = s.workspace()
    with pytest.raises(Conflict):
        turn(s, d, "text", text="My words.", provenance=None)
    assert not s.get(d["id"])["sentences"]


@pytest.mark.parametrize(
    "phrase",
    ["question please", "Kalam question please", "Please, review my assignment"],
)
def test_courtesy_aliases_remain_commands(phrase):
    assert command(phrase, bare=True) is not None


def test_courtesy_replacement_preserves_literal_case_and_punctuation():
    assert command("please replace light with Heat!", bare=True) == (
        "one_replace",
        ("light", "Heat!"),
    )
    assert command("Replace light with heat, please", bare=True) == (
        "one_replace",
        ("light", "heat"),
    )


def test_wake_word_in_real_answers_and_literal_escape(tmp_path):
    s = Store(tmp_path / "db")
    d = s.workspace()
    assert (
        interpret(d, "Kalam was born in Rameswaram.", "dictation")["action"] == "text"
    )
    assert (
        interpret(d, "column please review the wrong thing", "dictation")["action"]
        == "reprompt"
    )
    d = turn(s, d, **interpret(d, "dictate Kalam read books.", "dictation"))
    assert d["sentences"][0]["text"] == "Kalam read books."


@pytest.mark.parametrize(
    "review,send",
    [
        ("कलम समीक्षा करो", "कलम टीचर को भेजो"),
        ("Kalam samiksha karo", "Kalam teacher ko bhejo"),
    ],
)
def test_hindi_review_and_send_are_distinct(tmp_path, review, send):
    s = Store(tmp_path / "db")
    d = turn(s, s.workspace(), "text", text="My words.")
    d = turn(s, d, **interpret(d, review, "dictation"))
    assert d["proposal"]["kind"] == "submit" and not s.submissions()
    # Repeating review never counts as an agreement to deliver.
    assert interpret(d, review, "confirmation")["action"] == "submit"
    d = turn(s, d, **interpret(d, send, "confirmation"))
    assert len(s.submissions()) == 1 and d["receipt"]


def test_successive_removals_have_successive_undos_and_new_edit_history(tmp_path):
    s = Store(tmp_path / "db")
    d = s.workspace()
    for text in ["A", "B", "C"]:
        d = turn(s, d, "text", text=text)
    original = d["sentences"]
    for _ in range(2):
        d = turn(s, d, "remove_sentence", sentenceId=d["sentences"][0]["id"])
    d = turn(s, d, "undo")
    assert d["sentences"] == original[1:]
    d = turn(s, d, "undo")
    assert d["sentences"] == original
    d = turn(s, d, "text", text="New edit.")
    d = turn(s, d, "undo")
    assert d["sentences"] == original


def test_recovered_replacement_command_keeps_selection_without_inserting_it(tmp_path):
    from test_speech import wav

    s = Store(tmp_path / "db")
    d = turn(s, s.workspace(), "text", text="Plants make food.")
    d = turn(s, d, "choose_words")
    d = turn(s, d, "select_range", first=1, last=1)
    original = d["selection"]
    binding = {
        "purpose": "replacement",
        "nonce": d["nonce"],
        "baseTurnSeq": d["turnSeq"],
    }
    s.upload(d["id"], "edit", binding, wav())
    s.finish_job(
        "edit", {"text": "column review assignment", "raw": "column review assignment"}
    )
    d = turn(s, d, "apply_audio", jobId="edit", recovered=True)
    assert d["selection"] == original and d["proposal"] is None
    assert (
        d["mode"] == "replacement" and d["sentences"][0]["text"] == "Plants make food."
    )
