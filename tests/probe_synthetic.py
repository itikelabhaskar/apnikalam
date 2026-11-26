"""Optional synthetic diagnostic, NOT a human/accent/intelligibility benchmark.

docker compose --profile test run --rm test python tests/probe_synthetic.py
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
import httpx
from server.words import confirmation, command, number

base = os.getenv("SPEECH_URL", "http://speech:8001")
results = []
for source in ["हाँ", "नहीं", "एक", "दो से तीन", "कलम शब्द चुनो", "नदी के पास एक पेड़ है।"]:
    audio = httpx.post(base + "/synthesize", json={"text": source}, timeout=30)
    audio.raise_for_status()
    response = httpx.post(base + "/transcribe", content=audio.content, timeout=120)
    response.raise_for_status()
    result = response.json()
    text = result["text"]
    results.append(
        {
            "syntheticSource": source,
            **result,
            "confirmation": confirmation(text),
            "command": command(text),
            "number": number(text),
        }
    )
print(
    json.dumps(
        {"kind": "synthetic diagnostic only", "results": results},
        ensure_ascii=True,
        indent=2,
    )
)
