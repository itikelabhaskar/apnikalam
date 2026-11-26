"""Record/verify one fictional demo receipt across `docker compose restart`.

python tests/verify_restart.py save <temporary-reference.json>
docker compose restart
python tests/verify_restart.py verify <temporary-reference.json>
"""

import hashlib
import html
import http.cookiejar
import json
import os
from pathlib import Path
import sys
import time
import urllib.request

base = os.getenv("APP_URL", "http://localhost:8080")
mode, path = sys.argv[1], Path(sys.argv[2])
client = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
)


def request(route, body=None):
    req = urllib.request.Request(
        base + route,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with client.open(req, timeout=10) as response:
        return response.read().decode("utf8")


for attempt in range(30):
    try:
        health = json.loads(request("/api/health"))
        if (
            health["recognition"]["state"] == "ready"
            and health["synthesis"]["state"] == "ready"
        ):
            break
    except (OSError, ValueError):
        pass
    time.sleep(1)
else:
    raise RuntimeError("Local web/speech did not become ready")
request("/api/teacher/login", {"password": "demo-kalam"})
inbox = json.loads(request("/api/teacher/submissions"))
assert inbox, "A fictional approved receipt is required first"
if mode == "save":
    result = inbox[0]
    path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf8")
    print(
        json.dumps({"baselineReceipt": result["receipt"], "sha256": result["sha256"]})
    )
elif mode == "verify":
    before = json.loads(path.read_text(encoding="utf8"))
    after = next(s for s in inbox if s["id"] == before["id"])
    assert after == before, "Receipt/snapshot changed across restart"
    canonical = json.dumps(
        after["snapshot"], ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    assert hashlib.sha256(canonical.encode()).hexdigest() == after["sha256"]
    printed = request("/teacher/print/" + after["id"])
    assert after["sha256"] in printed
    for question in after["snapshot"]["questions"]:
        for sentence in question["sentences"]:
            assert html.escape(sentence["text"]) in printed
    print(
        json.dumps(
            {
                "receipt": after["receipt"],
                "sha256": after["sha256"],
                "snapshotAfterRestart": "identical",
                "printAfterRestart": "identical approved text",
                "health": health,
            },
            ensure_ascii=True,
        )
    )
else:
    raise ValueError("Use save or verify")
