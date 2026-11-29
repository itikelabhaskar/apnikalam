import hashlib
import threading
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from server import speech
from test_speech import wav


@pytest.mark.parametrize(
    "body",
    [
        {"text": "   "},
        {"text": "\u0000"},
        {"text": "\ud800"},
        {"text": "Question", "language": "hinglish"},
        {"text": "Question", "language": []},
        {"text": "Question", "speed": 0.25},
        {"text": "Question", "speed": 1.51},
        {"text": "Question", "speed": True},
        {"text": "Question", "speed": "1.2"},
        {"text": "Question", "speed": None},
        {"text": "Question", "speed": 10**400},
    ],
)
def test_synthesis_rejects_invalid_input(body):
    # Encode directly so the ASGI handler gets the escaped lone surrogate.
    import json

    client = TestClient(speech.app)
    response = client.post(
        "/synthesize",
        content=json.dumps(body),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 400


def test_unprepared_voice_is_explicit_and_defaults_to_hindi():
    client = TestClient(speech.app)
    health = client.get("/health").json()["synthesis"]
    assert health["state"] == "preparing"
    assert health["supportedLanguages"] == ["en", "hi"]
    assert health["languages"]["en"]["state"] == "preparing"

    result = client.post("/synthesize", json={"text": "पास में नदी है।"})
    assert result.status_code == 503
    assert result.json()["detail"]["language"] == "hi"
    assert result.json()["detail"]["state"] == "preparing"


@pytest.mark.parametrize(
    ("header", "expected"), [(None, "hi"), ("en", "en"), ("hi", "hi")]
)
def test_transcribe_binds_language_and_preserves_raw(monkeypatch, header, expected):
    heard = "  नदी cafe\u0301.  "

    def transcribe(source, *, language, **options):
        assert source.read(4) == b"RIFF"
        assert language == expected
        return iter([SimpleNamespace(text=heard)]), None

    monkeypatch.setattr(speech, "model", SimpleNamespace(transcribe=transcribe))
    monkeypatch.setitem(
        speech.status,
        "recognition",
        {"state": "ready", "revision": "pin", "profile": "turbo"},
    )
    client = TestClient(speech.app)
    headers = {} if header is None else {"X-Speech-Language": header}
    result = client.post("/transcribe", content=wav(), headers=headers)
    assert result.status_code == 200, result.text
    assert result.json()["raw"] == heard
    assert result.json()["modelRevision"] == "pin"


def test_transcribe_rejects_unsupported_capture_language():
    client = TestClient(speech.app)
    result = client.post(
        "/transcribe", content=wav(), headers={"X-Speech-Language": "roman"}
    )
    assert result.status_code == 400


def test_english_ready_while_hindi_is_preparing_and_retries_are_bounded(
    tmp_path, monkeypatch
):
    from server.neural_voice import VoiceService

    service = VoiceService(tmp_path, attempts=2, retry_delay=0)
    hindi_started = threading.Event()
    allow_hindi = threading.Event()
    calls = []

    def load(language):
        calls.append(language)
        if language == "hi":
            hindi_started.set()
            if not allow_hindi.wait(3):
                raise TimeoutError("test did not release Hindi setup")
            raise OSError("offline")
        return lambda text, speed: wav()

    monkeypatch.setattr(service, "_load_voice", load)
    worker = service.start_preparation()
    try:
        assert hindi_started.wait(3)
        health = service.health()
        assert health["state"] == "ready"
        assert health["languages"]["hi"]["state"] == "preparing"
        assert service.start_preparation() is None
    finally:
        allow_hindi.set()
        worker.join(3)

    assert service.health()["languages"]["hi"]["state"] == "error"
    assert calls == ["en", "hi", "hi"]

    def recovered(language):
        assert language == "hi"
        return lambda text, speed: wav()

    monkeypatch.setattr(service, "_load_voice", recovered)
    service.start_preparation().join(3)
    assert service.health()["languages"]["hi"]["state"] == "ready"


def test_voice_cache_uses_text_language_speed_and_has_byte_limit(tmp_path, monkeypatch):
    from server.neural_voice import VoiceService

    calls = []
    service = VoiceService(tmp_path, cache_bytes=100)

    def load(language):
        def render(text, speed):
            calls.append((language, text, speed))
            return b"x" * (101 if len(text) > 100 else 35)

        return render

    monkeypatch.setattr(service, "_load_voice", load)
    service.start_preparation().join(3)
    service.synthesize("Hello", "en", 1.0)
    service.synthesize("Hello", "en", 1.0)
    service.synthesize("Hello", "en", 1.1)
    service.synthesize("Hello", "hi", 1.0)
    service.synthesize("Hello ", "hi", 1.0)
    service.synthesize("Hello ", "hi", 1.0)
    service.synthesize("Hello", "en", 1.0)
    service.synthesize("a" * 101, "en", 1.0)
    service.synthesize("a" * 101, "en", 1.0)
    assert calls == [
        ("en", "Hello", 1.0),
        ("en", "Hello", 1.1),
        ("hi", "Hello", 1.0),
        ("hi", "Hello ", 1.0),
        ("en", "Hello", 1.0),
        ("en", "a" * 101, 1.0),
        ("en", "a" * 101, 1.0),
    ]


def test_model_artifact_is_verified_atomically_and_reused_offline(tmp_path):
    from server.neural_voice import ensure_artifact

    source = tmp_path / "public.bin"
    source.write_bytes(b"verified model")
    spec = {
        "name": "model.bin",
        "url": source.as_uri(),
        "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "bytes": len(source.read_bytes()),
    }
    cache = tmp_path / "cache"
    target = ensure_artifact(cache, spec)
    assert target.read_bytes() == b"verified model"
    source.unlink()
    assert ensure_artifact(cache, spec) == target

    target.write_bytes(b"corrupt model!")
    source.write_bytes(b"bad source!!!")
    with pytest.raises(RuntimeError, match="checksum"):
        ensure_artifact(cache, spec)
    assert target.read_bytes() == b"corrupt model!"
    assert list(cache.iterdir()) == [target]


def test_phonemizer_preserves_pause_attachment_and_hindi_retroflex():
    import time

    from server.neural_voice import phonemize

    stop = time.monotonic() + 5
    english = "".join(phonemize("Say yes, then listen. Ready?", "en-us", stop))
    hindi = "".join(phonemize("नदी के पास एक पेड़ है।", "hi", stop))
    assert ", " in english and ". " in english and english.rstrip().endswith("?")
    assert " ," not in english and " ." not in english and " ?" not in english
    assert "ɽ" in hindi and hindi.rstrip().endswith(".")
