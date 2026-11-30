"""Use recognizer-shaped output; whitespace must not break native pronunciation."""

import io
import math
import struct
import uuid
import wave
import pytest
from server.db import Store
from server.language import romanize
from server.words import normal


def turn(store, d, action, **extra):
    return store.turn(
        d["id"],
        {
            "eventId": str(uuid.uuid4()),
            "expectedVersion": d["turnSeq"],
            "action": action,
            **extra,
        },
    )


def recording():
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        f.writeframes(
            b"".join(
                struct.pack("<h", int(1800 * math.sin(i * 0.2))) for i in range(5000)
            )
        )
    return out.getvalue()


@pytest.mark.parametrize("readback", [False, True])
@pytest.mark.parametrize(
    "raw", [" पौधे अपना खाना बनाते हैं।", "  पौधे अपना खाना बनाते हैं। \n"]
)
def test_native_pronunciation_survives_recognizer_outer_whitespace(
    tmp_path, readback, raw
):
    s = Store(tmp_path / "db")
    d = turn(s, s.workspace(), "language", language="hi-Latn")
    d = turn(s, d, "readback_setting", enabled=readback)
    job = str(uuid.uuid4())
    s.upload(
        d["id"],
        job,
        {"purpose": "dictation", "nonce": d["nonce"], "baseTurnSeq": d["turnSeq"]},
        recording(),
    )
    s.finish_job(job, {"text": normal(raw), "raw": raw})
    d = turn(s, d, "apply_audio", jobId=job)
    assert s.job(d["id"], job)["raw"] == raw
    expected = romanize(normal(raw))
    if readback:
        assert d["proposal"]["text"] == expected
    else:
        assert d["sentences"][0]["text"] == expected
        assert d["sentences"][0]["pronunciation"] == raw
        d = turn(s, d, "repeat")
    assert any(
        normal(raw) in segment["spokenText"] and segment["language"] == "hi"
        for segment in d["speech"]
    )
