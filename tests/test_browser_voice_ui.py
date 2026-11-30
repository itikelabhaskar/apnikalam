from playwright.sync_api import sync_playwright, expect
from test_browser import live
from test_playback_browser import RecoveringVoice

FAKE = """{
localStorage.setItem('apni-narration','screen-reader');
window.browserSpoken=[];window.browserCancelled=0;
window.SpeechSynthesisUtterance=class{constructor(text){this.text=text}};
Object.defineProperty(window,'speechSynthesis',{configurable:true,value:{
 getVoices:()=>[{voiceURI:'english',name:'English test voice',lang:'en-US'},{voiceURI:'hindi',name:'Hindi test voice',lang:'hi-IN'}],
 addEventListener(){},removeEventListener(){},cancel(){window.browserCancelled++},
 speak(u){window.lastBrowserUtterance=u;window.browserSpoken.push({text:u.text,lang:u.lang});if(!window.holdBrowserVoice)setTimeout(()=>u.onend?.(),25)}
}});
}"""


def test_quota_error_can_use_explicit_browser_voice_and_remembers_choice():
    with live(RecoveringVoice()) as base, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.add_init_script(FAKE)
        calls = []
        page.on(
            "request", lambda r: calls.append(r.url) if "/api/read/" in r.url else None
        )
        page.goto(base)
        expect(page.locator("#editor")).to_be_visible()
        page.locator("[data-action=read_question]").click()
        expect(page.locator("#notice")).to_contain_text("voice service limit")
        expect(page.locator("#use-browser-voice")).to_be_visible()
        initial = len(calls)
        page.locator("#use-browser-voice").click()
        expect(page.locator("#audio-status")).to_contain_text(
            "Choose the microphone", timeout=12000
        )
        assert len(calls) == initial
        assert (
            page.evaluate("window.browserSpoken[0].text")
            == page.locator("#question-text").inner_text()
        )
        assert page.locator("#mic").get_attribute("aria-pressed") != "true"
        page.locator("#settings-toggle").click()
        expect(page.locator("#voice-output")).to_have_value("browser")
        expect(page.locator("#browser-voice-options")).to_be_visible()
        page.locator("#browser-voice-en").select_option("english")
        page.locator("#settings-close").click()
        page.reload()
        expect(page.locator("#editor")).to_be_visible()
        if page.locator("#restore").is_visible():
            page.locator("#restore").click()
        page.locator("#settings-toggle").click()
        expect(page.locator("#voice-output")).to_have_value("browser")
        expect(page.locator("#browser-voice-en")).to_have_value("english")
        page.locator("#settings-close").click()
        page.evaluate("window.holdBrowserVoice=true")
        page.locator("[data-action=read_question]").click()
        expect(page.locator("#audio-status")).to_contain_text("Reading aloud")
        page.locator("#stop").click()
        page.evaluate("window.lastBrowserUtterance.onend?.()")
        expect(page.locator("#audio-status")).to_contain_text("Stopped")
        assert page.evaluate("window.browserCancelled") > 0
        browser.close()
