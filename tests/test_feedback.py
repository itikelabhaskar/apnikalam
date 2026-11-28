import csv
import io
from fastapi.testclient import TestClient
from server.main import create_app
from test_turns import approve, done, turn


def delivered(tmp_path, text="नदी के पास एक पेड़ है।"):
    app = create_app(tmp_path / "feedback.db")
    client = TestClient(app)
    store = app.state.store
    draft = store.draft("p1", "a1-v1")
    draft = approve(store, turn(store, draft, "text", text=text))
    draft = done(store, turn(store, draft, "submit"))
    proposal = draft["proposal"]
    receipt = store.submit(
        draft["id"],
        "receipt-for-feedback",
        {
            "eventId": "deliver",
            "expectedVersion": draft["turnSeq"],
            "proposalId": proposal["id"],
            "replyNonce": proposal["replyNonce"],
            "contentRevision": draft["contentRevision"],
        },
    )
    return client, store, draft["id"], receipt


def test_teacher_notes_are_separate_idempotent_and_visible_to_correct_draft(tmp_path):
    client, store, draft, receipt = delivered(tmp_path)
    route = "/api/teacher/submissions/" + receipt["id"] + "/notes"
    body = {"eventId": "note-1", "text": "अपना उदाहरण भी लिखिए। <b>अपने शब्दों में</b>"}
    before = store.submission(receipt["id"])
    assert client.post(route, json=body).status_code == 401
    client.post("/api/teacher/login", json={"password": "demo-kalam"})
    first = client.post(route, json=body)
    assert first.status_code == 200, first.text
    assert first.json()["text"] == body["text"]
    assert client.post(route, json=body).json() == first.json()
    assert client.post(route, json={**body, "text": "changed"}).status_code == 409
    assert len(client.get(route).json()) == 1
    assert store.submission(receipt["id"]) == before
    client.post("/api/teacher/logout")
    assert client.get(route).status_code == 401
    notes = client.get("/api/drafts/" + draft + "/feedback").json()
    assert (
        notes["receipt"] == receipt["receipt"]
        and notes["notes"][0]["text"] == body["text"]
    )
    other = store.draft("p2", "a1-v1")
    assert client.get("/api/drafts/" + other["id"] + "/feedback").json()["notes"] == []


def test_empty_long_notes_rejected_and_persisted_notes_survive_reopen(tmp_path):
    client, store, draft, receipt = delivered(tmp_path)
    client.post("/api/teacher/login", json={"password": "demo-kalam"})
    route = "/api/teacher/submissions/" + receipt["id"] + "/notes"
    for text in ["", "  ", "x" * 501]:
        assert (
            client.post(route, json={"eventId": "bad", "text": text}).status_code == 422
        )
    client.post(
        route, json={"eventId": "good", "text": "A separate teacher note."}
    ).raise_for_status()
    second = TestClient(create_app(store.path))
    assert (
        second.get("/api/drafts/" + draft + "/feedback").json()["notes"][0]["text"]
        == "A separate teacher note."
    )
    assert store.submission(receipt["id"])["sha256"] == receipt["sha256"]


def test_gradebook_export_is_authenticated_frozen_and_sheet_safe(tmp_path):
    client, store, _, receipt = delivered(
        tmp_path, '=HYPERLINK("https://example.invalid")\nमेरी बात'
    )
    url = "/api/teacher/gradebook.csv"
    assert client.get(url).status_code == 401
    client.post("/api/teacher/login", json={"password": "demo-kalam"})
    response = client.get(url)
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert len(rows) == 2 and rows[0]["receipt"] == receipt["receipt"]
    assert rows[0]["answer"].startswith("'=HYPERLINK")
    assert rows[1]["answer"] == ""
    assert store.submission(receipt["id"])["snapshot"]["questions"][0]["sentences"][0][
        "text"
    ].startswith("=HYPERLINK")


def test_feedback_is_pinned_even_after_edit_or_resubmit(tmp_path):
    client, store, draft_id, first = delivered(tmp_path)
    store.add_receipt_note(first["id"], "first-note", "Feedback on the first copy")
    draft = store.get(draft_id)
    draft = approve(store, turn(store, draft, "text", text="A later addition"))
    response = client.get("/api/drafts/" + draft_id).json()
    assert first["id"] in [r["id"] for r in response["deliveredReceipts"]]
    draft = done(store, turn(store, draft, "submit"))
    proposal = draft["proposal"]
    second = store.submit(
        draft_id,
        "second-receipt",
        {
            "eventId": "second-delivery",
            "expectedVersion": draft["turnSeq"],
            "proposalId": proposal["id"],
            "replyNonce": proposal["replyNonce"],
            "contentRevision": draft["contentRevision"],
        },
    )
    store.add_receipt_note(second["id"], "second-note", "Feedback on the second copy")
    feedback = client.get(
        "/api/drafts/" + draft_id + "/feedback", params={"receiptId": first["id"]}
    ).json()
    assert feedback["receipt"] == first["receipt"]
    assert [r["text"] for r in feedback["notes"]] == ["Feedback on the first copy"]
    other = store.draft("p2", "a1-v1")
    assert (
        client.get(
            "/api/drafts/" + other["id"] + "/feedback",
            params={"receiptId": first["id"]},
        ).status_code
        == 404
    )
