import asyncio
import io
import wave
import pytest
from hosting.playback import VoicePlayback
from hosting.google_voice import VoiceBudget, VoiceError
from hosting.storage import BlobStorage, StorageUnavailable
from test_hosting import MemoryStorage


def wav():
    stream = io.BytesIO()
    with wave.open(stream, "wb") as f:
        f.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        f.writeframes(b"\0\1" * 2400)
    return stream.getvalue()


class Voice:
    async def speak(self, text, language):
        return wav()


def test_shared_cache_survives_new_instance_and_does_not_spend_quota():
    async def run():
        storage = MemoryStorage()
        budget = VoiceBudget(storage, limits={"live": 1, "tts": 1})
        expected = await VoicePlayback(storage, Voice(), budget, "a" * 64).render(
            "Question one?", "en"
        )

        class FailedVoice:
            async def speak(self, *args):
                raise VoiceError(429, "Quota reached")

        cached = await VoicePlayback(storage, FailedVoice(), budget, "b" * 64).render(
            "Question one?", "en"
        )
        assert cached == expected
        with pytest.raises(VoiceError):
            await VoicePlayback(storage, FailedVoice(), budget, "b" * 64).render(
                "Different question?", "en"
            )

    asyncio.run(run())


def test_slot_digest_mismatch_never_returns_wrong_question():
    async def run():
        store = MemoryStorage()
        play = VoicePlayback(store, Voice(), VoiceBudget(store), "a" * 64)
        key, digest = play.address("Question one?", "en")
        await store.save(key, b"AKVOICE1" + b"\0" * 32 + wav(), None)

        class VoiceFails:
            async def speak(self, *args):
                raise VoiceError(503, "Unavailable")

        with pytest.raises(VoiceError):
            await VoicePlayback(
                store, VoiceFails(), VoiceBudget(store), "a" * 64
            ).render("Question one?", "en")
        blob = BlobStorage("vercel_blob_rw_fictional_secret")
        assert blob.key(key).startswith("system/voice-cache/")
        assert len({play.address(str(i), "en")[0] for i in range(1000)}) <= 32

    asyncio.run(run())


def test_cache_write_failure_does_not_discard_generated_audio():
    class WriteFails(MemoryStorage):
        async def save(self, actor, data, expected):
            if actor.startswith("system:voice-cache:"):
                raise StorageUnavailable("Write unavailable")
            return await super().save(actor, data, expected)

    async def run():
        storage = WriteFails()
        assert (
            await VoicePlayback(
                storage, Voice(), VoiceBudget(storage), "a" * 64
            ).render("Question?", "en")
            == wav()
        )

    asyncio.run(run())
