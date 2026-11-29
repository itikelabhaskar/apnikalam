import io
import math
import struct
import wave
import pytest
from server.audio import validate_wav
from server.db import Store, Conflict
from test_turns import draft, turn, done

pytestmark = pytest.mark.readback_on


def wav(seconds=1, amplitude=3000):
    b = io.BytesIO()
    with wave.open(b, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(
            b"".join(
                struct.pack("<h", int(amplitude * math.sin(i * 0.1)))
                for i in range(int(16000 * seconds))
            )
        )
    return b.getvalue()


def test_audio_boundaries():
    assert validate_wav(wav())["seconds"] == 1
    for data in [b"garbage", wav(26), wav(1, 32767), wav(1, 0)]:
        with pytest.raises(ValueError):
            validate_wav(data)


def test_job_cancel_restart_recovery_and_late_purpose(tmp_path):
    s = Store(tmp_path / "db")
    d = draft(s)
    data = wav()
    binding = {"purpose": "dictation", "nonce": d["nonce"], "baseTurnSeq": d["turnSeq"]}
    s.upload(d["id"], "j1", binding, data)
    assert s.upload(d["id"], "j1", binding, data)["id"] == "j1"
    with pytest.raises(Conflict):
        s.upload(d["id"], "j1", binding, wav(2))
    s.cancel_job(d["id"], "j1")
    s.upload(d["id"], "j2", binding, data)
    assert not s.finish_job("j1", {"text": "हाँ", "raw": "हाँ"})
    s.interrupt_jobs()
    assert s.job(d["id"], "j2")["status"] == "interrupted"
    s.upload(d["id"], "j2", binding, data)
    d = turn(s, d, "resume")
    s.finish_job("j2", {"text": "हाँ", "raw": "हाँ"})
    d = turn(s, d, "apply_audio", jobId="j2")
    assert not d["sentences"] and d["proposal"]["text"] == "हाँ"
    d = done(s, d)
    s.upload(
        d["id"],
        "j3",
        {"purpose": "confirmation", "nonce": d["nonce"], "baseTurnSeq": d["turnSeq"]},
        data,
    )
    d = turn(s, d, "resume")
    s.finish_job("j3", {"text": "हाँ", "raw": "हाँ"})
    with pytest.raises(Conflict):
        turn(s, d, "apply_audio", jobId="j3")
    assert not s.get(d["id"])["sentences"]


def test_global_job_capacity_and_slot_release(tmp_path):
    from server.db import Capacity

    s = Store(tmp_path / "db")
    ds = [s.draft("p1", "a1-v1"), s.draft("p2", "a1-v1"), s.draft("p1", "a2-v1")]
    for i, d in enumerate(ds[:2]):
        s.upload(
            d["id"],
            str(i),
            {"purpose": "dictation", "nonce": d["nonce"], "baseTurnSeq": d["turnSeq"]},
            wav(),
        )
    d = ds[2]
    binding = {"purpose": "dictation", "nonce": d["nonce"], "baseTurnSeq": d["turnSeq"]}
    with pytest.raises(Capacity):
        s.upload(d["id"], "2", binding, wav())
    s.cancel_job(ds[0]["id"], "0")
    assert s.upload(d["id"], "2", binding, wav())["status"] == "queued"


def test_explicit_recovered_reply_cannot_approve(tmp_path):
    s = Store(tmp_path / "db")
    d = done(s, turn(s, draft(s), "text", text="लंबित"))
    s.upload(
        d["id"],
        "reply",
        {"purpose": "confirmation", "nonce": d["nonce"], "baseTurnSeq": d["turnSeq"]},
        wav(),
    )
    s.finish_job("reply", {"text": "हाँ", "raw": "हाँ"})
    with pytest.raises(Conflict):
        turn(s, d, "apply_audio", jobId="reply", recovered=True)
    assert not s.get(d["id"])["sentences"]


def test_raw_adapter_provenance_survives_confirmation(tmp_path):
    from test_turns import approve

    s = Store(tmp_path / "db")
    d = draft(s)
    s.upload(
        d["id"],
        "raw",
        {"purpose": "dictation", "nonce": d["nonce"], "baseTurnSeq": d["turnSeq"]},
        wav(),
    )
    s.finish_job("raw", {"text": "नदी", "raw": "  नदी  "})
    d = approve(s, turn(s, d, "apply_audio", jobId="raw"))
    assert d["sentences"][0]["text"] == "नदी"
    assert d["revisions"][-1]["raw"] == "  नदी  "


def test_cancel_before_upload_blocks_late_put_and_frees_slot(tmp_path):
    s = Store(tmp_path / "db")
    d = draft(s)
    assert s.cancel_job(d["id"], "not-uploaded")["status"] == "cancelled"
    binding = {"purpose": "dictation", "nonce": d["nonce"], "baseTurnSeq": d["turnSeq"]}
    assert s.upload(d["id"], "not-uploaded", binding, wav())["status"] == "cancelled"
    assert s.start_job("not-uploaded") is None
    assert s.upload(d["id"], "fresh", binding, wav())["status"] == "queued"


@pytest.mark.real_speech
def test_real_local_synthesis_and_recognition():
    import os
    import httpx

    base = os.environ.get("SPEECH_URL", "http://speech:8001")
    h = httpx.get(base + "/health", timeout=10).json()
    assert h["recognition"]["state"] == "ready", h
    profile = os.environ.get("APNI_EXPECT_ASR_PROFILE", "turbo")
    assert h["recognition"]["profile"] == profile, h
    audio = httpx.post(
        base + "/synthesize", json={"text": "नदी के पास एक पेड़ है।"}, timeout=30
    )
    assert audio.status_code == 200 and audio.content[:4] == b"RIFF"
    r = httpx.post(base + "/transcribe", content=audio.content, timeout=120)
    assert r.status_code == 200 and r.json()["text"].strip(), r.text
    result = r.json()
    assert result["modelProfile"] == profile
    assert result["modelRevision"] == h["recognition"]["revision"]
    # Synthetic fixture establishes plumbing only, never intelligibility or WER.
