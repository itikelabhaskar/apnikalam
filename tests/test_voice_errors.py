import asyncio
import httpx
import pytest
from hosting.google_voice import GoogleVoice, VoiceError
from test_voice import setup
from test_hosting import turn


@pytest.mark.parametrize("status", [401, 403])
def test_provider_authentication_error_is_specific_without_exposing_key(status, caplog):
    def transport(r):
        return httpx.Response(
            status, json={"error": {"message": "do-not-print-this-key"}}
        )

    voice = GoogleVoice(
        "do-not-print-this-key", httpx.MockTransport(transport), enabled=True
    )
    with pytest.raises(VoiceError) as e:
        asyncio.run(voice.speak("A fictional question?", "en"))
    assert e.value.status == 503 and "authenticate" in e.value.detail
    assert (
        "do-not-print-this-key" not in str(e.value)
        and "do-not-print-this-key" not in caplog.text
    )


def test_numeric_provider_retry_after_reaches_read_response():
    def transport(r):
        return httpx.Response(
            429, headers={"Retry-After": "60"}, json={"error": {"message": "not shown"}}
        )

    voice = GoogleVoice("fictional-key", httpx.MockTransport(transport), enabled=True)
    c, d, _ = setup(voice)
    d = turn(c, d, "read_question").json()
    s = d["speech"][0]
    r = c.get("/api/read/" + d["id"] + "/" + s["id"])
    assert r.status_code == 429 and r.headers.get("retry-after") == "60"
    assert "voice service limit" in r.json()["detail"]
