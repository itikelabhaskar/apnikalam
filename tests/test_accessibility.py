"""Automated checks complement, and do not replace, screen-reader user trials."""

import json
from pathlib import Path
import pytest
from playwright.sync_api import expect
from test_review_browser import change_language
from test_review_browser import review_page as fixture

review_page = fixture
pytestmark = [pytest.mark.browser, pytest.mark.readback_on]


def scan(page):
    source = Path("node_modules/axe-core/axe.min.js").read_text(encoding="utf8")
    page.evaluate(source)
    return page.evaluate("""async () => {
      const report = await axe.run(document, {runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa','wcag22aa']}});
      return {violations:report.violations.map(v=>({id:v.id,impact:v.impact,nodes:v.nodes.map(n=>({target:n.target,summary:n.failureSummary}))})), incomplete:report.incomplete.map(v=>v.id)};
    }""")


@pytest.mark.parametrize("lang", ["en", "hi", "hi-Latn"])
def test_language_workspace_and_proposal_axe_and_reflow(review_page, lang, tmp_path):
    page, _, _, _, _ = review_page
    if lang != "en":
        change_language(page, lang)
        expect(page.locator("html")).to_have_attribute("data-writing-language", lang)
    report = scan(page)
    (tmp_path / (lang + "-initial-axe.json")).write_text(
        json.dumps(report, ensure_ascii=False), encoding="utf8"
    )
    assert report["violations"] == [], report
    page.set_viewport_size({"width": 320, "height": 900})
    page.locator("html").evaluate(
        "el => {el.dataset.textSize='extra-large';el.dataset.contrast='high'}"
    )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#typed").evaluate("el=>el.open=true")
    page.locator("#typed-text").fill("My EXACT words: DNA, dna.")
    page.locator("#typed-submit").click()
    expect(page.locator("#proposal")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    report = scan(page)
    assert report["violations"] == [], report


def test_keyboard_skip_shortcuts_focus_and_no_page_load_audio(review_page):
    page, _, _, _, seen = review_page
    requests = []
    page.on(
        "request", lambda r: requests.append(r.url) if "/api/read/" in r.url else None
    )
    page.reload()
    expect(page.locator("#editor")).to_be_visible()
    assert not requests and not seen
    page.keyboard.press("Tab")
    expect(page.get_by_role("link", name="Skip to workspace")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#workspace")).to_be_focused()
    expect(page.locator("#mic")).to_be_enabled()
    page.keyboard.press("Alt+m")
    expect(page.locator("#mic")).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Escape")
    expect(page.locator("#mic")).to_have_attribute("aria-pressed", "false")
    assert not seen
