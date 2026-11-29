"""Explicit playback remains audible; the local teacher desk needs no sign-in."""

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect
from server.main import create_app
from test_review_browser import review_page as fixture

review_page = fixture


@pytest.mark.browser
@pytest.mark.parametrize("action", ["read_question", "repeat", "help"])
def test_explicit_listen_plays_even_in_screen_reader_mode(review_page, action):
    page, _, _, _, seen = review_page
    assert page.locator("#sr-mode").is_checked()
    page.evaluate("""() => {
      window.questionPlays=0;
      const start=AudioBufferSourceNode.prototype.start;
      AudioBufferSourceNode.prototype.start=function(...args){window.questionPlays++;return start.apply(this,args)};
    }""")
    if action == "read_question":
        page.locator('[data-action="read_question"]').click()
    else:
        page.locator("#advanced-tools").evaluate("el=>el.open=true")
        page.locator('[data-command="' + action + '"]').click()
    page.wait_for_function("() => window.questionPlays>0", timeout=5000)
    expect(page.locator("#sr-mode")).to_be_checked()
    expect(page.locator("#mic")).not_to_have_attribute("aria-pressed", "true")
    assert seen == []


@pytest.mark.browser
def test_teacher_desk_opens_directly_without_a_password(review_page):
    page, url, _, _, _ = review_page
    page.goto(url + "/teacher")
    expect(page.locator("#desk")).to_be_visible()
    expect(page.locator("#refresh")).to_be_enabled()
    assert page.locator('input[type="password"],#login-form,#logout').count() == 0


def test_teacher_routes_work_without_login_and_keep_origin_checks(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("APNI_TEACHER_PASSWORD", "unused-legacy-setting")
    client = TestClient(create_app(tmp_path / "teacher.db"))
    assert client.get("/api/teacher/classroom").status_code == 200
    assert client.get("/api/teacher/submissions").status_code == 200
    assert client.get("/api/teacher/gradebook.csv").status_code == 200
    assert "demoPassword" not in client.get("/api/classroom").json()
    assert (
        client.post(
            "/api/teacher/pupils",
            json={"name": "Practice learner", "class": "9"},
            headers={"Origin": "https://unrelated.example"},
        ).status_code
        == 403
    )
