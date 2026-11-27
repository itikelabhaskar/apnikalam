"""Diagnostic model comparison on eSpeak audio, never a human quality claim.

The optional small candidate is pinned and checked, and does not change the app.
Run with --small to download it; results go to stdout as JSON.
"""

import io
import json
import os
from pathlib import Path
import sys
import time
import httpx
from faster_whisper import WhisperModel

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.speech import ensure_cached_model  # noqa: E402

cache = Path(os.getenv("MODEL_CACHE", "/models"))
manifest_path = Path(__file__).resolve().parents[1] / "server" / "model_manifest.json"
manifest = json.loads(manifest_path.read_text())
models = [("base-greedy", cache / manifest["historical"]["base"]["revision"])]
if "--small" in sys.argv:
    models.append(
        ("small-greedy", ensure_cached_model(cache, manifest["profiles"]["small"]))
    )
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
