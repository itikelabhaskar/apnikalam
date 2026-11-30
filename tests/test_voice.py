"""Hosted voice boundaries; provider stand-ins are explicit, not speech evidence."""

import base64
import io
import json
import math
import struct
import uuid
import wave
import httpx
import pytest
from fastapi.testclient import TestClient
from hosting.application import hosted_app
from hosting.google_voice import GoogleVoice, VoiceError, VoiceBudget
from test_hosting import MemoryStorage, establish, turn


class VoiceStub:
    enabled = True

    def __init__(self):
        self.calls = []

    async def token(self, language):
        self.calls.append(language)
        return {
            "name": "auth_tokens/fictional-one-use",
            "setup": {"model": "models/gemini-3.5-transcribe-live"},
        }

    async def speak(self, text, language):
        self.calls.append((text, language))
        return b"fixture-audio"


def setup(voice=None):
    storage = MemoryStorage()
    c = TestClient(hosted_app(storage, voice=voice or VoiceStub()))
    establish(c)
    d = c.post("/api/workspace", json={}).json()
    return c, d, storage


def binding(d):
    return {
        "purpose": d["capturePurpose"] if "capturePurpose" in d else "dictation",
        "nonce": d["nonce"],
        "baseTurnSeq": d["turnSeq"],
    }


def audio():
    b = io.BytesIO()
    with wave.open(b, "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        f.writeframes(
            b"".join(
                struct.pack("<h", int(2000 * math.sin(i * 0.2))) for i in range(5000)
            )
        )
    return base64.b64encode(b.getvalue()).decode()


def session(c, d, **extra):
    return c.post(
        "/api/host/live-token",
        json={
            "draftId": d["id"],
            "jobId": str(uuid.uuid4()),
            "binding": binding(d),
            **extra,
        },
    )


def test_live_result_is_literal_and_only_applied_by_existing_turn():
    c, d, _ = setup()
    token = session(c, d)
    assert token.status_code == 200
    t = token.json()
    result = {
        "ticketId": t["ticketId"],
        "text": "DNA, dna. Uh, I think so.",
        "audio": audio(),
    }
    r = c.post("/api/host/live-result", json=result)
    assert r.status_code == 200 and r.json()["status"] == "ready"
    assert c.get("/api/drafts/" + d["id"]).json()["sentences"] == []
    assert c.post("/api/host/live-result", json=result).json()["id"] == r.json()["id"]
    applied = turn(c, d, "apply_audio", jobId=r.json()["id"]).json()
    assert applied["sentences"][0]["text"] == result["text"]
    assert not applied.get("receipt")


def test_token_binding_and_cross_browser_access_fail_closed():
    c, d, _ = setup()
    assert session(c, d, binding={**binding(d), "nonce": "stale"}).status_code == 409
    another = TestClient(c.app)
    establish(another)
    assert session(another, d).status_code == 409
    t = session(c, d).json()
    d = turn(c, d, "text", text="A later thought.").json()
    r = c.post(
        "/api/host/live-result",
        json={"ticketId": t["ticketId"], "text": "Old words.", "audio": audio()},
    )
    assert r.status_code == 409
    assert (
        c.get("/api/drafts/" + d["id"]).json()["sentences"][0]["text"]
        == "A later thought."
    )


def test_cancelled_job_cannot_be_revived_and_empty_result_is_refused():
    c, d, _ = setup()
    t = session(c, d).json()
    assert (
        c.delete("/api/drafts/" + d["id"] + "/audio/" + t["jobId"]).status_code == 200
    )
    assert (
        c.post(
            "/api/host/live-result",
            json={"ticketId": t["ticketId"], "text": "late", "audio": audio()},
        ).status_code
        == 409
    )
    t = session(c, d).json()
    assert (
        c.post(
            "/api/host/live-result",
            json={"ticketId": t["ticketId"], "text": "  ", "audio": audio()},
        ).status_code
        == 422
    )


def test_read_routes_speak_native_source_and_no_key_reaches_browser():
    voice = VoiceStub()
    c, d, _ = setup(voice)
    h = c.get("/api/health").json()
    assert h["recognition"]["state"] == "ready"
    assert h["recognition"]["provider"] == "Online voice"
    assert h["recognition"]["model"] == "Online speech recognition"
    assert (
        "wss://generativelanguage.googleapis.com"
        in c.get("/").headers["content-security-policy"]
    )
    d = turn(c, d, "read_question").json()
    segment = d["speech"][0]
    r = c.get("/api/read/" + d["id"] + "/" + segment["id"])
    assert r.status_code == 200 and r.content == b"fixture-audio"
    assert voice.calls[-1][0] == segment.get("spokenText", segment["text"])
    assert c.get("/api/notice?text=private").status_code == 405


def test_durable_budget_shared_between_instances_and_capped():
    storage = MemoryStorage()

    async def run():
        first = VoiceBudget(storage, limits={"live": 2, "tts": 2})
        await first.reserve("a" * 64, "live")
        await VoiceBudget(storage, limits={"live": 2, "tts": 2}).reserve(
            "b" * 64, "live"
        )
        with pytest.raises(VoiceError) as e:
            await first.reserve("c" * 64, "live")
        assert e.value.status == 429

    import asyncio

    asyncio.run(run())


def test_provider_wire_locks_verbatim_and_redacts_errors():
    calls = []

    def transport(r):
        calls.append(json.loads(r.content))
        return httpx.Response(200, json={"name": "auth_tokens/test"})

    import asyncio

    v = GoogleVoice("never-display-this", httpx.MockTransport(transport), enabled=True)
    result = asyncio.run(v.token("en"))
    body = calls[0]
    assert body["uses"] == 1 and "bidiGenerateContentSetup" in body
    cfg = body["bidiGenerateContentSetup"]
    assert cfg["inputAudioTranscription"]["mode"] == "VERBATIM"
    assert cfg["realtimeInputConfig"]["automaticActivityDetection"]["disabled"]
    assert "fieldMask" not in body  # Entire setup locked, including absent tools.
    assert result["name"] == "auth_tokens/test"

    def bad(r):
        return httpx.Response(429, json={"error": {"message": "never-display-this"}})

    v = GoogleVoice("never-display-this", httpx.MockTransport(bad), enabled=True)
    with pytest.raises(VoiceError) as e:
        asyncio.run(v.token("en"))
    assert e.value.status == 429 and "never-display-this" not in str(e.value)


def test_recording_can_be_stopped_even_if_google_key_is_disabled():
    voice = VoiceStub()
    c, d, _ = setup(voice)
    token = session(c, d).json()
    voice.enabled = False
    stopped = c.delete("/api/drafts/" + d["id"] + "/audio/" + token["jobId"])
    assert stopped.status_code == 200 and stopped.json()["status"] == "cancelled"
    assert (
        c.get("/api/drafts/" + d["id"] + "/audio/" + token["jobId"]).json()["status"]
        == "cancelled"
    )
    assert turn(c, d, "text", text="Typing still works.").status_code == 200


def test_project_budget_cannot_collide_with_a_browser_workspace():
    import hashlib
    from hosting.storage import BlobStorage

    old_key = hashlib.sha256(b"apni-hosted-voice-budget-v1").hexdigest()
    store = MemoryStorage()
    c = TestClient(hosted_app(store, voice=VoiceStub()), raise_server_exceptions=False)
    assert c.post("/api/host/session", json={"actor": old_key}).status_code == 200
    d = c.post("/api/workspace", json={}).json()
    assert session(c, d).status_code == 200
    storage = BlobStorage("vercel_blob_rw_fictional_secret")
    assert storage.key(VoiceBudget.KEY).startswith("system/")
    assert VoiceBudget.KEY != old_key
