from playwright.sync_api import sync_playwright, expect
from test_browser import live


def test_menu_pagination_matches_english_and_hindi_interface():
    with live() as base, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(base)
        expect(page.locator("#editor")).to_be_visible()
        page.locator("#typed").evaluate("e=>e.open=true")
        page.locator("#typed-text").fill("one two three four five six seven")
        page.locator("#typed-submit").click()
        expect(page.locator("#answers")).to_contain_text("seven")
        page.locator("[data-command=choose_words]").click()
        expect(page.locator("[data-action=page_next]")).to_have_text("Next page")
        expect(page.locator("[data-action=page_previous]")).to_have_text(
            "Previous page"
        )
        page.locator("[data-action=page_next]").click()
        expect(page.locator("#menu-options")).to_contain_text("six")
        page.locator("[data-command=cancel]").click()
        page.locator("#settings-toggle").click()
        page.locator("#language").select_option("hi")
        page.locator("#settings-close").click()
        page.locator("[data-command=choose_words]").click()
        expect(page.locator("[data-action=page_next]")).to_have_text("अगला पन्ना")
        expect(page.locator("[data-action=page_previous]")).to_have_text("पिछला पन्ना")
        browser.close()
