"""Bounded shared cache for generated read-aloud, never microphone recordings."""

import hashlib
import io
import wave
from .google_voice import TTS_MODEL, TTS_VOICE
from .storage import MAX_IMAGE, StorageUnavailable, WriteConflict

HEADER = b"AKVOICE1"
SLOTS = 32


class VoicePlayback:
    def __init__(self, storage, voice, budget, actor):
        self.storage, self.voice, self.budget, self.actor = (
            storage,
            voice,
            budget,
            actor,
        )

    @staticmethod
    def address(text, language):
        digest = hashlib.sha256(
            (
                "v1\0" + TTS_MODEL + "\0" + TTS_VOICE + "\0" + language + "\0" + text
            ).encode()
        ).digest()
        return "system:voice-cache:v1:" + str(digest[0] % SLOTS), digest

    @staticmethod
    def valid(audio):
        if len(audio) < 44 or len(audio) > MAX_IMAGE - len(HEADER) - 32:
            return False
        try:
            with wave.open(io.BytesIO(audio), "rb") as f:
                frames = f.readframes(f.getnframes())
                return (
                    f.getnchannels() == 1
                    and f.getsampwidth() == 2
                    and f.getcomptype() == "NONE"
                    and 8000 <= f.getframerate() <= 48000
                    and len(frames) == f.getnframes() * 2
                    and bool(frames)
                )
        except (wave.Error, EOFError, ValueError):
            return False

    async def render(self, text, language):
        key, digest = self.address(text, language)
        try:
            data, etag = await self.storage.load(key)
        except StorageUnavailable:
            data, etag = None, None
        prefix = HEADER + digest
        if data and data.startswith(prefix) and self.valid(data[len(prefix) :]):
            return data[len(prefix) :]
        await self.budget.reserve(self.actor, "tts")
        audio = await self.voice.speak(text, language)
        if self.valid(audio):
            try:
                await self.storage.save(key, prefix + audio, etag)
            except (StorageUnavailable, WriteConflict):
                pass  # Generated audio remains usable; another request may have filled the slot.
        return audio
