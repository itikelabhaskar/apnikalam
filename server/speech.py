"""Unpublished speech service. No SQLite, keys, hints or text generation."""

import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import urllib.request
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import Response
from .words import normal
from .audio import validate_wav

app = FastAPI()
status = {
    "recognition": {"state": "preparing", "model": "faster-whisper base / int8"},
    "synthesis": {"state": "preparing", "engine": "eSpeak NG Hindi"},
}
model = None
lock = threading.Lock()
slots = threading.BoundedSemaphore(2)


def prepare():
    global model
    if not lock.acquire(blocking=False):
        return
    started = time.monotonic()
    try:
        status["recognition"] = {
            "state": "preparing",
            "model": "faster-whisper base / int8",
            "detail": "मॉडल कैश जाँचा जा रहा है",
        }
        manifest = json.loads(
            Path(__file__).with_name("model_manifest.json").read_text()
        )
        cache = Path(os.environ.get("MODEL_CACHE", "/models")) / manifest["revision"]
        cache.mkdir(parents=True, exist_ok=True)
        for name, expected in manifest["files"].items():
            p = cache / name

            def valid():
                if not p.exists():
                    return False
                b = p.read_bytes()
                h = (
                    hashlib.sha256(b).hexdigest()
                    if len(expected) == 64
                    else hashlib.sha1(
                        b"blob " + str(len(b)).encode() + b"\0" + b
                    ).hexdigest()
                )
                return h == expected

            if not valid():
                status["recognition"]["detail"] = "डाउनलोड: " + name
                url = f"https://huggingface.co/{manifest['repo']}/resolve/{manifest['revision']}/{name}"
                temp = p.with_suffix(".part")
                with (
                    urllib.request.urlopen(url, timeout=120) as r,
                    temp.open("wb") as f,
                ):
                    while chunk := r.read(1024 * 1024):
                        f.write(chunk)
                temp.replace(p)
                if not valid():
                    p.unlink()
                    raise RuntimeError("Model checksum mismatch: " + name)
        from faster_whisper import WhisperModel

        model = WhisperModel(
            str(cache),
            device="cpu",
            compute_type="int8",
            cpu_threads=int(os.environ.get("ASR_THREADS", "4")),
            num_workers=2,
            local_files_only=True,
        )
        status["recognition"] = {
            "state": "ready",
            "model": "faster-whisper base / int8",
            "revision": manifest["revision"],
            "prepareSeconds": round(time.monotonic() - started, 2),
        }
    except Exception as ex:
        status["recognition"] = {
            "state": "error",
            "detail": str(ex)[:300],
            "model": "faster-whisper base / int8",
        }
    finally:
        lock.release()


@app.on_event("startup")
def startup():
    threading.Thread(target=prepare, daemon=True).start()
    threading.Thread(target=check_synthesis, daemon=True).start()


@app.get("/health")
def health():
    return status


@app.post("/retry")
def retry():
    if status["recognition"]["state"] != "preparing":
        threading.Thread(target=prepare, daemon=True).start()
    threading.Thread(target=check_synthesis, daemon=True).start()
    return status


@app.post("/synthesize")
def synthesize(body: dict):
    text = body.get("text", "")
    if not isinstance(text, str) or not 1 <= len(text) <= 20000:
        raise HTTPException(400, "Invalid speech segment")
    with tempfile.TemporaryDirectory() as folder:
        p = Path(folder) / "speech.wav"
        try:
            subprocess.run(
                ["espeak-ng", "-v", "hi", "-s", "155", "-w", str(p), "--stdin"],
                input=text.encode(),
                check=True,
                timeout=90,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            data = p.read_bytes()
            if not data.startswith(b"RIFF"):
                raise ValueError("Invalid synthesis output")
            status["synthesis"] = {"state": "ready", "engine": "eSpeak NG Hindi"}
            return Response(data, media_type="audio/wav")
        except Exception as ex:
            status["synthesis"] = {"state": "error", "detail": str(ex)[:200]}
            raise HTTPException(503, "Hindi synthesis unavailable") from ex


def check_synthesis():
    try:
        synthesize({"text": "अपनी कलम तैयार है।"})
    except HTTPException:
        pass  # synthesize records the explicit error state.


@app.post("/transcribe")
async def transcribe(request: Request):
    if status["recognition"]["state"] != "ready":
        raise HTTPException(503, status["recognition"])
    data = await request.body()
    try:
        validate_wav(data)
    except ValueError as ex:
        raise HTTPException(422, str(ex)) from ex
    # Run CPU work away from the ASGI loop, keeping health/retry responsive.
    import asyncio

    return await asyncio.to_thread(recognize, data)


def recognize(data):
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "Speech busy", headers={"Retry-After": "3"})
    try:
        start = time.monotonic()
        segments, info = model.transcribe(
            io.BytesIO(data),
            language="hi",
            task="transcribe",
            beam_size=5,
            condition_on_previous_text=False,
            vad_filter=True,
            initial_prompt=None,
        )
        raw = "".join(s.text for s in segments)
        return {
            "text": normal(raw),
            "raw": raw,
            "provider": "faster-whisper",
            "modelRevision": status["recognition"]["revision"],
            "seconds": round(time.monotonic() - start, 3),
        }
    finally:
        slots.release()
