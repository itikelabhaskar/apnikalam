from fastapi.testclient import TestClient
from server.main import create_app
from test_turns import turn, approve, done


def test_capture_purpose_is_issued_by_authoritative_server(tmp_path):
    from uuid import uuid4

    c = TestClient(create_app(tmp_path / "db"))
    d = c.post("/api/drafts", json={"pupilId": "p1", "assignmentId": "a1-v1"}).json()
    assert d["capturePurpose"] == "dictation"
    d = c.post(
        "/api/drafts/" + d["id"] + "/turns",
        json={
            "eventId": str(uuid4()),
            "expectedVersion": d["turnSeq"],
            "action": "text",
            "text": "अपना वाक्य",
        },
    ).json()
    assert d["capturePurpose"] is None
    p = d["proposal"]
    d = c.post(
        "/api/drafts/" + d["id"] + "/turns",
        json={
            "eventId": str(uuid4()),
            "expectedVersion": d["turnSeq"],
            "action": "readback_done",
            "proposalId": p["id"],
            "promptNonce": p["promptNonce"],
        },
    ).json()
    assert d["capturePurpose"] == "confirmation"


def test_teacher_auth_versions_receipt_and_escaped_print(tmp_path):
    app = create_app(tmp_path / "db")
    c = TestClient(app)
    assert c.get("/").status_code == 200
    assert c.get("/api/teacher/submissions").status_code == 401
    assert (
        c.post("/api/teacher/login", json={"password": "demo-kalam"}).status_code == 200
    )
    assert (
        "Secure"
        not in c.cookies.jar._cookies["testserver.local"]["/"]["teacher"].__str__()
    )
    assert (
        c.post(
            "/api/teacher/pupils",
            headers={"Origin": "https://evil.example"},
            json={"name": "x", "class": "9"},
        ).status_code
        == 403
    )
    s = app.state.store
    d = s.draft("p1", "a1-v1")
    d = approve(s, turn(s, d, "text", text="<script>alert(1)</script> मेरी बात"))
    d = done(s, turn(s, d, "submit"))
    p = d["proposal"]
    r = s.submit(
        d["id"],
        "print1",
        {
            "eventId": "send",
            "expectedVersion": d["turnSeq"],
            "proposalId": p["id"],
            "replyNonce": p["replyNonce"],
            "contentRevision": d["contentRevision"],
        },
    )
    assert len(c.get("/api/teacher/submissions").json()) == 1
    html = c.get("/teacher/print/" + r["id"]).text
    assert "&lt;script&gt;" in html and "<script>alert(1)</script>" not in html
    assert "मेरी बात" in html and r["sha256"] in html
    assert c.post("/api/teacher/logout").status_code == 200
    assert c.get("/teacher/print/" + r["id"]).status_code == 401


def test_custom_unicode_password_is_hidden_and_https_cookie_secure(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("APNI_TEACHER_PASSWORD", "कक्षा-सुरक्षित-123")
    c = TestClient(create_app(tmp_path / "db"), base_url="https://testserver")
    assert c.get("/api/classroom").json()["demoPassword"] is None
    response = c.post("/api/teacher/login", json={"password": "कक्षा-सुरक्षित-123"})
    assert response.status_code == 200
    assert (
        "Secure" in response.headers["set-cookie"]
        and "HttpOnly" in response.headers["set-cookie"]
    )
