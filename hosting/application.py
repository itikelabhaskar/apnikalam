"""Reuse the verified domain/UI with isolated, durable, per-browser SQLite images."""

import os
import json
import re
import secrets
import sqlite3
import tempfile
import zlib
from contextlib import closing
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlparse
from fastapi import FastAPI
from starlette.responses import JSONResponse, Response
from .storage import BlobStorage, WriteConflict, StorageUnavailable, MAX_IMAGE
from .google_voice import GoogleVoice, VoiceBudget
from .voice_routes import attach_voice

_bootstrap = tempfile.TemporaryDirectory(prefix="kalam-bootstrap-")
os.environ["APNI_DB"] = str(Path(_bootstrap.name) / "seed.db")
from server.main import create_app  # noqa: E402

COOKIE = "kalam_practice"
VOICE_DETAIL = (
    "Online voice is not connected yet. Type an answer or use your screen reader."
)
MAX_BODY = 128 * 1024


def unpack(data):
    if not data.startswith(b"AKDB1"):
        raise StorageUnavailable("Practice storage format is unavailable")
    try:
        decoder = zlib.decompressobj()
        image = decoder.decompress(data[5:], MAX_IMAGE + 1)
        if len(image) > MAX_IMAGE or not decoder.eof or decoder.unused_data:
            raise ValueError("Bounded image required")
        if not image.startswith(b"SQLite format 3\0"):
            raise ValueError("SQLite image required")
        return image
    except (ValueError, zlib.error):
        raise StorageUnavailable(
            "Practice storage could not be opened; it was not reset"
        ) from None


def snapshot(path, root):
    target = root / "snapshot.db"
    with (
        closing(sqlite3.connect(path)) as source,
        closing(sqlite3.connect(target)) as dest,
    ):
        source.backup(dest)
    image = target.read_bytes()
    if len(image) > MAX_IMAGE:
        raise StorageUnavailable(
            "Practice workspace is full; keep a local copy before starting again"
        )
    return b"AKDB1" + zlib.compress(image)


class DurablePractice:
    def __init__(self, storage, voice=None):
        self.storage = storage
        self.voice = voice or GoogleVoice()
        self.budget = VoiceBudget(storage)
        self.static = create_app(Path(_bootstrap.name) / (secrets.token_hex(8) + ".db"))

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.static(scope, receive, send)
        original_send = send

        async def send(message):
            if message["type"] == "http.response.start":
                message = {
                    **message,
                    "headers": [
                        (k, v)
                        for k, v in message["headers"]
                        if k.lower() != b"content-security-policy"
                    ]
                    + [
                        (
                            b"content-security-policy",
                            b"default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; media-src 'self' blob:; connect-src 'self' wss://generativelanguage.googleapis.com; worker-src 'self'; img-src 'self' data:; frame-ancestors 'none'",
                        )
                    ],
                }
            await original_send(message)

        headers = dict(scope["headers"])
        cookies = SimpleCookie()
        try:
            cookies.load(headers.get(b"cookie", b"").decode("latin1"))
        except Exception:
            pass
        supplied = cookies.get(COOKIE)
        actor = supplied.value if supplied else ""
        fresh_cookie = not re.fullmatch(r"[a-f0-9]{64}", actor)
        establish_cookie = False
        path, method = scope["path"], scope["method"]

        async def respond(response):
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "same-origin"
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; media-src 'self' blob:; connect-src 'self' wss://generativelanguage.googleapis.com; worker-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
            )
            if establish_cookie:
                response.set_cookie(
                    COOKIE,
                    actor,
                    httponly=True,
                    secure=scope["scheme"] == "https",
                    samesite="strict",
                    max_age=30 * 86400,
                )
            await response(scope, receive, send)

        if method not in ["GET", "HEAD", "OPTIONS"]:
            origin = headers.get(b"origin", b"").decode("latin1")
            host = headers.get(b"host", b"").decode("latin1")
            if origin and (
                urlparse(origin).netloc != host
                or urlparse(origin).scheme != scope["scheme"]
            ):
                return await respond(
                    JSONResponse(
                        {"detail": "Same-origin writes required"}, status_code=403
                    )
                )
        if path == "/api/host/session":
            if method != "POST":
                return await respond(
                    JSONResponse({"detail": "Use POST"}, status_code=405)
                )
            data = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                data.extend(message.get("body", b""))
                if len(data) > 1024:
                    return await respond(
                        JSONResponse(
                            {"detail": "Session request too large"}, status_code=413
                        )
                    )
                if not message.get("more_body"):
                    break
            try:
                candidate = json.loads(data)["actor"]
                if not isinstance(candidate, str) or not re.fullmatch(
                    r"[a-f0-9]{64}", candidate
                ):
                    raise ValueError()
            except (ValueError, KeyError, TypeError):
                return await respond(
                    JSONResponse(
                        {"detail": "A browser session is required"}, status_code=422
                    )
                )
            if fresh_cookie:
                actor = candidate
                establish_cookie = True
            return await respond(
                JSONResponse(
                    {"ready": True, "actor": actor, "voiceReady": self.voice.enabled}
                )
            )
        if path == "/api/health":
            state = "ready" if self.voice.enabled else "unconfigured"
            return await respond(
                JSONResponse(
                    {
                        "web": "ready",
                        "database": "private snapshot storage",
                        "recognition": {
                            "state": state,
                            "provider": "Google Live",
                            "model": "gemini-3.5-transcribe-live",
                            "detail": "Online speech uses Google. Use fictional practice answers."
                            if self.voice.enabled
                            else VOICE_DETAIL,
                        },
                        "synthesis": {
                            "state": state,
                            "detail": "Natural Google voice"
                            if self.voice.enabled
                            else VOICE_DETAIL,
                            "languages": {
                                lang: {"state": state} for lang in ["en", "hi"]
                            },
                        },
                    }
                )
            )
        if path == "/api/notice" and self.voice.enabled:
            return await respond(
                JSONResponse({"detail": "Use POST /api/host/speak"}, status_code=405)
            )
        speech_path = path.startswith(
            (
                "/api/read/",
                "/api/notice",
                "/api/speech/",
                "/api/picker/read",
                "/api/host/live-",
                "/api/host/speak",
            )
        ) or re.search(r"/audio(?:/|$)", path)
        blocked_speech = (
            not self.voice.enabled
            or path.startswith(("/api/picker/", "/api/speech/"))
            or (re.search(r"/audio(?:/|$)", path) and method not in ["GET", "DELETE"])
        )
        domain_job_operation = method in ["GET", "DELETE"] and re.fullmatch(
            r"/api/drafts/[^/]+/audio/[^/]+", path
        )
        if speech_path and blocked_speech and not domain_job_operation:
            return await respond(
                JSONResponse({"detail": VOICE_DETAIL}, status_code=503)
            )
        if path in ["/docs", "/redoc", "/openapi.json"]:
            return await respond(JSONResponse({"detail": "Not found"}, status_code=404))
        stateful = (
            path.startswith("/api/") and path != "/api/languages"
        ) or path.startswith("/teacher/print/")

        if not stateful:
            # Static/navigation responses never replace browser identity.
            return await self.static(scope, receive, send)
        if fresh_cookie:
            return await respond(
                JSONResponse(
                    {"detail": "Open the writing page to initialise this browser"},
                    status_code=428,
                )
            )

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > (
                4 * 1024 * 1024 if path == "/api/host/live-result" else MAX_BODY
            ):
                return await respond(
                    JSONResponse(
                        {"detail": "Use a shorter practice request"}, status_code=413
                    )
                )
            if not message.get("more_body"):
                break
        first = True

        async def replay_receive():
            nonlocal first
            if first:
                first = False
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        try:
            stored, etag = await self.storage.load(actor)
            with tempfile.TemporaryDirectory(prefix="kalam-request-") as tmp:
                root = Path(tmp)
                db = root / "classroom.db"
                if stored is not None:
                    db.write_bytes(unpack(stored))
                local = create_app(db)
                if self.voice.enabled:
                    attach_voice(local, self.voice, self.budget, actor)
                messages = []

                async def collect(message):
                    messages.append(message)

                await local(scope, replay_receive, collect)
                start = next(m for m in messages if m["type"] == "http.response.start")
                if method not in ["GET", "HEAD", "OPTIONS"] and start["status"] < 400:
                    updated = snapshot(db, root)
                    if updated != stored:
                        await self.storage.save(actor, updated, etag)
                data = b"".join(
                    m.get("body", b"")
                    for m in messages
                    if m["type"] == "http.response.body"
                )
                result = Response(data, status_code=start["status"])
                result.raw_headers = list(start["headers"])
                return await respond(result)
        except WriteConflict as ex:
            return await respond(JSONResponse({"detail": str(ex)}, status_code=409))
        except (StorageUnavailable, sqlite3.DatabaseError) as ex:
            detail = (
                str(ex)
                if isinstance(ex, StorageUnavailable)
                else "Practice storage could not be opened. It has not been reset."
            )
            return await respond(JSONResponse({"detail": detail}, status_code=503))


def hosted_app(storage=None, voice=None):
    outer = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    outer.mount("/", DurablePractice(storage or BlobStorage(), voice))
    return outer
