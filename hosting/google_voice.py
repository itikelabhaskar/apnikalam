"""Google's public wire API. Credentials and provider errors never reach logs/UI."""

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
import time
import wave
import logging
import httpx
from .storage import WriteConflict, VOICE_BUDGET_KEY

LIVE_MODEL = "gemini-3.5-transcribe-live"
TTS_MODEL = "gemini-3.1-flash-tts-preview"
TTS_VOICE = "Sulafat"
API = "https://generativelanguage.googleapis.com/v1beta/"
log = logging.getLogger(__name__)


class VoiceError(Exception):
    def __init__(self, status, detail, retry_after=None):
        self.status, self.detail = status, detail
        value = str(retry_after) if retry_after is not None else ""
        self.retry_after = (
            str(min(int(value), 3600)) if value.isdigit() and len(value) <= 6 else None
        )
        super().__init__(detail)


class VoiceBudget:
    """One durable daily ceiling across instances and anonymous browser sessions."""

    KEY = VOICE_BUDGET_KEY

    def __init__(self, storage, limits=None):
        self.storage = storage
        self.limits = limits or {"live": 300, "tts": 600}

    async def reserve(self, actor, kind):
        today = datetime.now(timezone.utc).date().isoformat()
        for _ in range(4):
            raw, etag = await self.storage.load(self.KEY)
            data = json.loads(raw) if raw else {}
            if data.get("day") != today:
                data = {"day": today, "live": 0, "tts": 0, "actors": {}}
            counts = data["actors"].setdefault(actor, {"live": 0, "tts": 0})
            if (
                data[kind] >= self.limits[kind]
                or counts[kind] >= {"live": 60, "tts": 120}[kind]
            ):
                raise VoiceError(
                    429,
                    "The online voice practice limit has been reached for today. Your saved work is safe; you can still type.",
                )
            data[kind] += 1
            counts[kind] += 1
            try:
                await self.storage.save(
                    self.KEY, json.dumps(data, separators=(",", ":")).encode(), etag
                )
                return
            except WriteConflict:
                continue
        raise VoiceError(429, "Voice is busy. Please try again in a moment.")


class GoogleVoice:
    def __init__(self, key=None, transport=None, enabled=None):
        self.key = key if key is not None else os.environ.get("GEMINI_API_KEY", "")
        self.enabled = bool(self.key) and (
            enabled
            if enabled is not None
            else os.environ.get("GEMINI_VOICE_ENABLED") == "1"
        )
        self.transport = transport
        self.cache = {}

    async def request(self, route, body):
        operation = "read-aloud" if ":generateContent" in route else "transcription"
        if not self.enabled:
            raise VoiceError(
                503,
                "Online voice is not connected. Type an answer or use your screen reader.",
            )
        try:
            async with httpx.AsyncClient(
                timeout=40, transport=self.transport
            ) as client:
                response = await client.post(
                    API + route, headers={"x-goog-api-key": self.key}, json=body
                )
            retry_after = response.headers.get("retry-after")
            if response.status_code == 429:
                log.warning(
                    "voice_provider_failure operation=%s category=quota status=429",
                    operation,
                )
                raise VoiceError(
                    429,
                    "Read-aloud reached the voice service limit. Try again later. You can still read the question on screen or use your screen reader."
                    if operation == "read-aloud"
                    else "Google voice quota is temporarily unavailable. Your recording is kept on this device. Try reconnecting later or type instead.",
                    retry_after=retry_after,
                )
            if response.status_code in [401, 403]:
                log.warning(
                    "voice_provider_failure operation=%s category=authentication status=%s",
                    operation,
                    response.status_code,
                )
                raise VoiceError(
                    503,
                    "The site's voice service could not authenticate. Please notify the site owner. You can still read the question on screen or use your screen reader.",
                    retry_after=retry_after,
                )
            if not response.is_success:
                log.warning(
                    "voice_provider_failure operation=%s category=upstream status=%s",
                    operation,
                    response.status_code,
                )
                raise VoiceError(
                    503,
                    "Google voice could not connect. Your saved work is safe. Try again or type instead.",
                    retry_after=retry_after,
                )
            return response.json()
        except (httpx.HTTPError, ValueError, KeyError):
            log.warning(
                "voice_provider_failure operation=%s category=connection", operation
            )
            raise VoiceError(
                503, "Google voice is unavailable. Try again or use your screen reader."
            ) from None

    async def token(self, language):
        now = datetime.now(timezone.utc)
        setup = {
            "model": "models/" + LIVE_MODEL,
            "generationConfig": {"responseModalities": ["TEXT"]},
            "inputAudioTranscription": {
                "mode": "VERBATIM",
                "languageCodes": ["en-IN"] if language == "en" else ["hi-IN", "en-IN"],
            },
            "realtimeInputConfig": {"automaticActivityDetection": {"disabled": True}},
        }
        result = await self.request(
            "auth_tokens",
            {
                "uses": 1,
                "expireTime": (now + timedelta(seconds=90)).isoformat(),
                "newSessionExpireTime": (now + timedelta(seconds=45)).isoformat(),
                # No fieldMask: the ENTIRE setup (including no tools) is locked.
                "bidiGenerateContentSetup": setup,
            },
        )
        name = result.get("name", "")
        if not isinstance(name, str) or not name.startswith("auth_tokens/"):
            raise VoiceError(
                503, "Google did not provide a live voice session. Please retry."
            )
        return {"name": name, "setup": setup}

    async def speak(self, text, language):
        if not isinstance(text, str) or not 1 <= len(text) <= 4000:
            raise VoiceError(
                422, "Use a shorter spoken passage (up to 4000 characters)."
            )
        cache_key = hashlib.sha256((language + "\0" + text).encode()).hexdigest()
        cached = self.cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < 600:
            return cached[1]
        result = await self.request(
            "models/" + TTS_MODEL + ":generateContent",
            {
                "contents": [
                    {
                        "parts": [
                            {
                                "text": "Read the following words exactly, clearly and naturally in a warm, calm tone. Do not add words.\n"
                                + text
                            }
                        ]
                    }
                ],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {
                        "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": TTS_VOICE}}
                    },
                },
            },
        )
        try:
            part = next(
                p["inlineData"]
                for p in result["candidates"][0]["content"]["parts"]
                if "inlineData" in p
            )
            if not part["mimeType"].startswith("audio/l16"):
                raise ValueError()
            pcm = base64.b64decode(part["data"], validate=True)
            if not pcm or len(pcm) % 2 or len(pcm) > 5 * 1024 * 1024:
                raise ValueError()
            stream = io.BytesIO()
            with wave.open(stream, "wb") as out:
                out.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
                out.writeframes(pcm)
            audio = stream.getvalue()
        except (KeyError, StopIteration, ValueError, TypeError):
            raise VoiceError(
                503,
                "The voice returned no playable audio. Try Listen again or use your screen reader.",
            ) from None
        if len(self.cache) >= 32:
            self.cache.pop(next(iter(self.cache)))
        self.cache[cache_key] = (time.monotonic(), audio)
        return audio
