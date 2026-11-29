"""Unpublished speech service. No SQLite, keys, hints or text generation."""

from contextlib import asynccontextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import threading
import time
import urllib.request
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import Response
from .words import normal
from .audio import validate_wav
from .neural_voice import (
    LANGUAGES,
    MAX_SPEED,
    MAX_TEXT,
    MIN_SPEED,
    SpeechInputError,
    VoiceBusy,
    VoiceService,
    VoiceUnavailable,
)

DEFAULT_PROFILE = "turbo"
PROFILES = json.loads(Path(__file__).with_name("model_manifest.json").read_text())[
    "profiles"
]
status = {"recognition": {"state": "preparing"}}
voice_service = VoiceService(Path(os.environ.get("MODEL_CACHE", "/models")))
model = None
lock = threading.Lock()
# Bound the working set even when two browser jobs, or a picker and a job,
# reach the speech process concurrently. Rejected jobs stay retryable.
slots = threading.BoundedSemaphore(1)


def profile_settings():
    profile = os.environ.get("APNI_ASR_PROFILE") or DEFAULT_PROFILE
    if profile not in PROFILES:
        raise ValueError("APNI_ASR_PROFILE must be turbo or small")
    return {"profile": profile, **PROFILES[profile]}


def matches_checksum(path, expected):
    try:
        with path.open("rb") as source:
            if len(expected) == 64:
                actual = hashlib.file_digest(source, "sha256").hexdigest()
            else:
                digest = hashlib.sha1(
                    b"blob " + str(os.fstat(source.fileno()).st_size).encode() + b"\0"
                )
                actual = hashlib.file_digest(source, lambda: digest).hexdigest()
        return actual == expected
    except FileNotFoundError:
        return False


def ensure_cached_model(cache, settings, progress=None):
    cache = cache / settings["revision"]
    cache.mkdir(parents=True, exist_ok=True)
    for name, expected in settings["files"].items():
        target = cache / name
        if matches_checksum(target, expected):
            continue
        if progress:
            progress(name)
        url = f"https://huggingface.co/{settings['repo']}/resolve/{settings['revision']}/{name}"
        temp = target.with_name(target.name + ".part")
        try:
            with (
                urllib.request.urlopen(url, timeout=120) as source,
                temp.open("wb") as output,
            ):
                shutil.copyfileobj(source, output, length=1024 * 1024)
            if not matches_checksum(temp, expected):
                raise RuntimeError("Model checksum mismatch: " + name)
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    return cache


def prepare(settings, identity):
    global model
    started = time.monotonic()
    try:

        def downloading(name):
            status["recognition"]["detail"] = "डाउनलोड: " + name

        cache = ensure_cached_model(
            Path(os.environ.get("MODEL_CACHE", "/models")), settings, downloading
        )
        from faster_whisper import WhisperModel

        model = WhisperModel(
            str(cache),
            device="cpu",
            compute_type="int8",
            cpu_threads=int(os.environ.get("ASR_THREADS", "4")),
            num_workers=1,
            local_files_only=True,
        )
        status["recognition"] = {
            **identity,
            "state": "ready",
            "prepareSeconds": round(time.monotonic() - started, 2),
        }
    except Exception as ex:
        status["recognition"] = {**identity, "state": "error", "detail": str(ex)[:300]}
    finally:
        lock.release()


def start_preparation():
    if not lock.acquire(blocking=False):
        return
    try:
        settings = profile_settings()
    except ValueError as ex:
        status["recognition"] = {"state": "error", "detail": str(ex)}
        lock.release()
        return
    identity = {key: settings[key] for key in ("profile", "model", "revision")}
    status["recognition"] = {
        **identity,
        "state": "preparing",
        "detail": "मॉडल कैश जाँचा जा रहा है",
    }
    try:
        threading.Thread(target=prepare, args=(settings, identity), daemon=True).start()
    except RuntimeError as ex:
        status["recognition"] = {**identity, "state": "error", "detail": str(ex)}
        lock.release()


@asynccontextmanager
async def lifespan(_app):
    start_preparation()
    voice_service.start_preparation()
    yield


app = FastAPI(lifespan=lifespan)


@app.get("/health")
def health():
    return {**status, "synthesis": voice_service.health()}


@app.post("/retry")
def retry():
    if status["recognition"]["state"] == "error":
        start_preparation()
    voice_service.start_preparation()
    return health()


@app.post("/synthesize")
def synthesize(body: dict):
    text = body.get("text", "")
    language = body.get("language", "hi")
    speed = body.get("speed", 1.0)
    if not isinstance(text, str) or not 1 <= len(text) <= MAX_TEXT or not text.strip():
        raise HTTPException(400, "Invalid speech segment")
    if "\x00" in text or any(0xD800 <= ord(char) <= 0xDFFF for char in text):
        raise HTTPException(400, "Invalid speech segment")
    if language not in LANGUAGES:
        raise HTTPException(400, "Speech language must be en or hi")
    if type(speed) not in (int, float) or not MIN_SPEED <= speed <= MAX_SPEED:
        raise HTTPException(
            400, f"Speech speed must be between {MIN_SPEED} and {MAX_SPEED}"
        )
    try:
        data = voice_service.synthesize(text, language, float(speed))
    except SpeechInputError as ex:
        raise HTTPException(400, str(ex)) from ex
    except VoiceBusy as ex:
        raise HTTPException(
            429, "Local voice busy", headers={"Retry-After": "1"}
        ) from ex
    except VoiceUnavailable as ex:
        raise HTTPException(503, ex.status) from ex
    return Response(data, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@app.post("/transcribe")
async def transcribe(request: Request):
    language = request.headers.get("X-Speech-Language", "hi")
    if language not in LANGUAGES:
        raise HTTPException(400, "Speech language must be en or hi")
    if status["recognition"]["state"] != "ready":
        raise HTTPException(503, status["recognition"])
    data = await request.body()
    try:
        validate_wav(data)
    except ValueError as ex:
        raise HTTPException(422, str(ex)) from ex
    # Run CPU work away from the ASGI loop, keeping health/retry responsive.
    import asyncio

    return await asyncio.to_thread(recognize, data, language)


def recognize(data, language="hi"):
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "Speech busy", headers={"Retry-After": "3"})
    try:
        start = time.monotonic()
        segments, _ = model.transcribe(
            io.BytesIO(data),
            language=language,
            task="transcribe",
            beam_size=5,
            condition_on_previous_text=False,
            vad_filter=True,
            initial_prompt=None,
        )
        raw = "".join(s.text for s in segments)
        return {
            "text": normal(raw),
            "raw": raw,
            "provider": "faster-whisper",
            "modelRevision": status["recognition"]["revision"],
            "modelProfile": status["recognition"]["profile"],
            "seconds": round(time.monotonic() - start, 3),
        }
    finally:
        slots.release()
