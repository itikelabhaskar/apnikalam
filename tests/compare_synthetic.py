"""Diagnostic model comparison on eSpeak audio, never a human quality claim.

The optional small candidate is pinned and checked, and does not change the app.
Run with --small to download it; results go to stdout as JSON.
"""

import hashlib
import io
import json
import os
from pathlib import Path
import sys
import time
import urllib.request

import httpx
from faster_whisper import WhisperModel

cache = Path(os.getenv("MODEL_CACHE", "/models"))
base_manifest = json.loads(Path("/app/server/model_manifest.json").read_text())
models = [("base-greedy", cache / base_manifest["revision"])]
if "--small" in sys.argv:
    repo = "Systran/faster-whisper-small"
    rev = "536b0662742c02347bc0e980a01041f333bce120"
    path = cache / rev
    path.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(
        f"https://huggingface.co/api/models/{repo}/revision/{rev}?blobs=true",
        timeout=30,
    ) as r:
        metadata = json.load(r)
    for item in metadata["siblings"]:
        name = item["rfilename"]
        if name not in ["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"]:
            continue
        target = path / name
        expected = item.get("lfs", {}).get("sha256") or item["blobId"]

        def valid():
            if not target.exists():
                return False
            data = target.read_bytes()
            actual = (
                hashlib.sha256(data).hexdigest()
                if len(expected) == 64
                else hashlib.sha1(
                    b"blob " + str(len(data)).encode() + b"\0" + data
                ).hexdigest()
            )
            return actual == expected

        if not valid():
            with (
                urllib.request.urlopen(
                    f"https://huggingface.co/{repo}/resolve/{rev}/{name}", timeout=120
                ) as r,
                target.open("wb") as f,
            ):
                while chunk := r.read(1024 * 1024):
                    f.write(chunk)
            assert valid(), name + " checksum mismatch"
    models.append(("small-greedy", path))
texts = ["हाँ", "नहीं", "एक", "दो से तीन", "कलम शब्द चुनो", "नदी के पास एक पेड़ है।"]
speech = os.getenv("SPEECH_URL", "http://speech:8001")
audio = []
for text in texts:
    response = httpx.post(speech + "/synthesize", json={"text": text}, timeout=30)
    response.raise_for_status()
    audio.append(response.content)
results = []
for name, path in models:
    model = WhisperModel(
        str(path),
        device="cpu",
        compute_type="int8",
        cpu_threads=4,
        local_files_only=True,
    )
    rows = []
    for text, data in zip(texts, audio):
        started = time.monotonic()
        segments, _ = model.transcribe(
            io.BytesIO(data),
            language="hi",
            beam_size=5,
            temperature=0.0,
            condition_on_previous_text=False,
            vad_filter=True,
            initial_prompt=None,
        )
        rows.append(
            {
                "syntheticSource": text,
                "transcript": "".join(s.text for s in segments).strip(),
                "seconds": round(time.monotonic() - started, 3),
            }
        )
    results.append({"model": name, "rows": rows})
    del model
print(
    json.dumps(
        {"kind": "synthetic comparison only", "results": results},
        ensure_ascii=True,
        indent=2,
    )
)
