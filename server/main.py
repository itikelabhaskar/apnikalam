from concurrent.futures import ThreadPoolExecutor
import csv
import io
import json
from datetime import datetime
import hashlib
import hmac
import html
import os
from pathlib import Path
import secrets
import time
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
import httpx
from fastapi import FastAPI, Request, HTTPException, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from .db import Store, Conflict, Capacity, Refusal
from .turns import target, selected_text, CAPTURE_PURPOSES
from .words import MENUS, tokens, ALPHABETS, inspect_text, number, EN_COMMANDS
from .language import guide, content_language, romanize

WEB = Path(__file__).resolve().parents[1] / "web"
SPEECH = os.environ.get("SPEECH_URL", "http://speech:8001")


def create_app(path=None):
    app = FastAPI()
    store = Store(path or os.environ.get("APNI_DB", "/data/classroom.db"))
    app.state.store = store
    pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="speech-job")
    store.interrupt_jobs()
    password = os.environ.get("APNI_TEACHER_PASSWORD") or "demo-kalam"

    def teacher(request):
        token = request.cookies.get("teacher", "")
        key = hashlib.sha256(token.encode()).hexdigest()
        with store.connection() as c:
            r = c.execute(
                "SELECT expires FROM sessions WHERE token=?", (key,)
            ).fetchone()
            if not r or r["expires"] < time.time():
                raise HTTPException(401, "टीचर लॉगिन करें")

    def enrich(d, request):
        t = target(d)
        work = {
            **d,
            "tokens": tokens(t["text"]) if t else [],
            "target": t,
            "selectedText": selected_text(d),
            "capturePurpose": CAPTURE_PURPOSES.get(d["mode"]),
            "deliveredReceipts": [
                {k: r[k] for k in ["id", "receipt", "contentRevision", "createdAt"]}
                for r in store.receipts_for_draft(d["id"])
            ],
        }
        if request.headers.get("x-draft-view") == "work":
            work.pop("revisions", None)
            work.pop("menuItems", None)
        return work

    def process(jobid):
        work = store.start_job(jobid)
        if not work:
            return
        j, audio = work
        try:
            r = httpx.post(
                SPEECH + "/transcribe",
                content=audio,
                headers={
                    "X-Speech-Language": "en" if j.get("language") == "en" else "hi"
                },
                timeout=150,
            )
            r.raise_for_status()
            result = r.json()
            if not result.get("text"):
                raise ValueError("आवाज़ समझ नहीं आई। फिर बोलें।")
            store.finish_job(jobid, result)
        except (httpx.TransportError, httpx.HTTPStatusError) as ex:
            retryable = isinstance(
                ex, httpx.TransportError
            ) or ex.response.status_code in {429, 500, 502, 503, 504}
            store.finish_job(jobid, error=str(ex)[:300], retryable=retryable)
        except Exception as ex:
            store.finish_job(jobid, error=str(ex)[:300])

    @app.middleware("http")
    async def origin(request, call_next):
        if request.method not in ["GET", "HEAD", "OPTIONS"]:
            o = request.headers.get("origin")
            if o and (
                urlparse(o).netloc != request.url.netloc
                or urlparse(o).scheme != request.url.scheme
            ):
                return JSONResponse(
                    {"detail": "Same-origin writes required"}, status_code=403
                )
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Cache-Control"] = (
            "no-store" if request.url.path.startswith("/api") else "no-cache"
        )
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; media-src 'self' blob:; connect-src 'self'; worker-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
        )
        return response

    @app.exception_handler(Conflict)
    async def conflict(request, ex):
        detail = str(ex)
        path = request.url.path.split("/")
        if len(path) > 3 and path[2] == "drafts":
            try:
                detail = str(guide(store.get(path[3]), detail))
            except Conflict:
                pass
        return JSONResponse(
            {"detail": detail},
            status_code=429
            if isinstance(ex, Capacity)
            else 422
            if isinstance(ex, Refusal)
            else 409,
            headers={"Retry-After": "3"} if isinstance(ex, Capacity) else None,
        )

    @app.get("/api/health")
    async def health():
        with store.connection() as c:
            c.execute("SELECT 1")
        try:
            async with httpx.AsyncClient(timeout=2) as c:
                speech = (await c.get(SPEECH + "/health")).json()
        except Exception:
            speech = {
                "recognition": {
                    "state": "error",
                    "detail": "Speech service unavailable; retry shortly",
                },
                "synthesis": {"state": "error"},
            }
        return {"web": "ready", "database": "ready", **speech}

    @app.post("/api/speech/retry")
    async def retry():
        try:
            async with httpx.AsyncClient(timeout=5) as c:
                return (await c.post(SPEECH + "/retry")).json()
        except httpx.HTTPError as ex:
            raise HTTPException(503, "Speech service unavailable") from ex

    @app.get("/api/classroom")
    def classroom(pupil: str | None = None):
        return {
            **store.classroom(pupil),
            "menus": {
                **MENUS,
                "englishCommands": EN_COMMANDS,
                "romanCommands": {
                    c["action"]: romanize(c["label"]) for c in MENUS["commands"]
                },
            },
            "alphabets": {
                k: [
                    {
                        "literal": v,
                        "label": inspect_text(v),
                        "englishLabel": inspect_text(v, language="en"),
                    }
                    for v in vs
                ]
                for k, vs in ALPHABETS.items()
            },
            "demoPassword": None
            if os.environ.get("APNI_TEACHER_PASSWORD")
            else "demo-kalam",
        }

    @app.get("/api/languages")
    def languages():
        copy = json.loads((WEB / "ui-text.json").read_text(encoding="utf8"))
        return {
            "hi": copy,
            "hi-Latn": {key: romanize(value) for key, value in copy.items()},
        }

    @app.post("/api/drafts")
    def draft(body: dict, request: Request):
        return enrich(store.draft(body["pupilId"], body["assignmentId"]), request)

    @app.post("/api/workspace")
    def workspace(request: Request, response: Response):
        d = store.workspace(request.cookies.get("writing_workspace"))
        response.set_cookie(
            "writing_workspace",
            d["id"],
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
            max_age=30 * 86400,
        )
        return enrich(d, request)

    @app.get("/api/drafts/{id}")
    def get(id: str, request: Request):
        return enrich(store.get(id), request)

    @app.post("/api/drafts/{id}/turns")
    def turn(id: str, body: dict, request: Request, replayOnly: bool = False):
        return enrich(store.turn(id, body, replay_only=replayOnly), request)

    @app.put("/api/drafts/{id}/submissions/{submission_id}")
    def submit(id: str, submission_id: str, body: dict):
        return store.submit(id, submission_id, body)

    @app.put("/api/drafts/{id}/audio/{jobid}")
    async def upload(id: str, jobid: str, request: Request):
        if len(jobid) > 100:
            raise HTTPException(422, "jobId too long")
        if int(request.headers.get("content-length", "0")) > 5 * 1024 * 1024:
            raise HTTPException(413, "5 MiB limit")
        binding = {
            "purpose": request.headers.get("x-purpose"),
            "nonce": request.headers.get("x-nonce"),
            "baseTurnSeq": int(request.headers.get("x-turn-seq", "-1")),
        }
        # Bounded even when requests omit Content-Length.
        chunks = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > 5 * 1024 * 1024:
                raise HTTPException(413, "5 MiB limit")
            chunks.append(chunk)
        j = store.upload(id, jobid, binding, b"".join(chunks))
        pool.submit(process, jobid)
        return JSONResponse(j, status_code=202)

    @app.get("/api/drafts/{id}/audio/{jobid}")
    def job(id: str, jobid: str):
        return store.job(id, jobid)

    @app.delete("/api/drafts/{id}/audio/{jobid}")
    def cancel(id: str, jobid: str):
        return store.cancel_job(id, jobid)

    async def speak(text, lang=None):
        try:
            async with httpx.AsyncClient(timeout=95) as c:
                r = await c.post(
                    SPEECH + "/synthesize",
                    json={
                        "text": text,
                        "language": lang or content_language(text, {"language": "en"}),
                    },
                )
            r.raise_for_status()
            return Response(r.content, media_type="audio/wav")
        except httpx.HTTPError as ex:
            raise HTTPException(
                503,
                "The voice is preparing or unavailable. Try Listen again, or use your screen reader.",
            ) from ex

    @app.get("/api/read/{id}/{segmentid}")
    async def read(id: str, segmentid: str):
        d = store.get(id)
        segment = next((s for s in d["speech"] if s["id"] == segmentid), None)
        if not segment:
            raise HTTPException(409, "Segment changed; repeat read-back")
        return await speak(
            segment.get("spokenText", segment["text"]), segment.get("language")
        )

    @app.get("/api/picker/read")
    async def read_picker(pupil: str | None = None, ids: str | None = None):
        cl = store.classroom(pupil)
        options = (
            cl["pupils"]
            if not pupil
            else [a for a in cl["assignments"] if pupil in a["pupils"]]
        )
        if ids is not None:
            available = {x["id"]: x for x in options}
            selected = ids.split(",") if ids else []
            if any(id not in available for id in selected):
                raise HTTPException(409, "सूची बदली। सूची फिर सुनें।")
            options = [available[id] for id in selected]
        if not options:
            return await speak(
                "अभी इस विद्यार्थी को कोई काम नहीं दिया गया है।"
                if pupil
                else "अभी कोई विद्यार्थी नहीं है।"
            )
        return await speak(
            ("विद्यार्थी का नंबर बोलिए। " if not pupil else "काम का नंबर बोलिए। ")
            + " । ".join(
                f"{i}. {x['name'] if not pupil else x['title'] + '। संस्करण ' + str(x['version'])}"
                for i, x in enumerate(options, 1)
            )
        )

    @app.get("/api/notice")
    async def read_notice(text: str):
        if not 1 <= len(text) <= 500:
            raise HTTPException(422, "छोटा संदेश चाहिए")
        return await speak(text)

    @app.post("/api/picker/audio")
    async def picker_audio(request: Request):
        from .audio import validate_wav

        data = await request.body()
        try:
            validate_wav(data)
        except ValueError as ex:
            raise HTTPException(422, str(ex)) from ex
        try:
            async with httpx.AsyncClient(timeout=150) as c:
                r = await c.post(SPEECH + "/transcribe", content=data)
            r.raise_for_status()
            result = r.json()
            return {"number": number(result["text"]), "raw": result["raw"]}
        except httpx.HTTPError as ex:
            raise HTTPException(503, "बोला नंबर समझ नहीं आया। फिर बोलें या नंबर चुनें।") from ex

    @app.post("/api/teacher/login")
    def login(body: dict, request: Request, response: Response):
        if not hmac.compare_digest(
            str(body.get("password", "")).encode("utf8"), password.encode("utf8")
        ):
            raise HTTPException(401, "पासवर्ड सही नहीं है")
        token = secrets.token_urlsafe(32)
        with store.transaction() as c:
            c.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
            c.execute(
                "INSERT INTO sessions VALUES (?,?)",
                (hashlib.sha256(token.encode()).hexdigest(), time.time() + 12 * 3600),
            )
        response.set_cookie(
            "teacher",
            token,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
            max_age=43200,
        )
        return {"ok": True}

    @app.post("/api/teacher/logout")
    def logout(request: Request, response: Response):
        with store.transaction() as c:
            c.execute(
                "DELETE FROM sessions WHERE token=?",
                (
                    hashlib.sha256(
                        request.cookies.get("teacher", "").encode()
                    ).hexdigest(),
                ),
            )
        response.delete_cookie("teacher")
        return {"ok": True}

    @app.get("/api/teacher/classroom")
    def teacher_classroom(request: Request):
        teacher(request)
        return store.classroom()

    @app.get("/api/teacher/submissions")
    def inbox(request: Request):
        teacher(request)
        return store.submissions()

    @app.get("/api/teacher/submissions/{id}/notes")
    def receipt_notes(id: str, request: Request):
        teacher(request)
        return store.receipt_notes(id)

    @app.post("/api/teacher/submissions/{id}/notes")
    def add_receipt_note(id: str, body: dict, request: Request):
        teacher(request)
        text, event_id = body.get("text"), body.get("eventId")
        if (
            not isinstance(text, str)
            or not 1 <= len(text) <= 500
            or not text.strip()
            or not isinstance(event_id, str)
            or not 1 <= len(event_id) <= 80
        ):
            raise HTTPException(
                422, "Enter a note of 1-500 characters and a valid operation ID"
            )
        return store.add_receipt_note(id, event_id, text)

    @app.get("/api/drafts/{id}/feedback")
    def student_feedback(id: str, receiptId: str | None = None):
        store.get(id)
        receipts = store.receipts_for_draft(id)
        receipt = (
            next((r for r in receipts if r["id"] == receiptId), None)
            if receiptId
            else next(iter(receipts), None)
        )
        if receiptId and not receipt:
            raise HTTPException(404, "Receipt does not belong to this draft")
        return {
            "receiptId": receipt["id"] if receipt else None,
            "receipt": receipt["receipt"] if receipt else None,
            "notes": store.receipt_notes(receipt["id"]) if receipt else [],
        }

    @app.get("/api/drafts/{id}/feedback/{note_id}/audio")
    async def read_teacher_note(id: str, note_id: str):
        return await speak(store.note_for_draft(id, note_id)["text"])

    @app.get("/api/teacher/gradebook.csv")
    def gradebook(request: Request):
        teacher(request)
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            [
                "receipt",
                "student",
                "class",
                "assignment",
                "version",
                "content_revision",
                "submitted_utc",
                "question",
                "answer",
            ]
        )

        def cell(value):
            value = str(value)
            return (
                "'" + value
                if value.lstrip().startswith(("=", "+", "-", "@"))
                or value.startswith(("\t", "\r", "\n"))
                else value
            )

        for submission in store.submissions():
            snapshot = submission["snapshot"]
            for question in snapshot["questions"]:
                writer.writerow(
                    [
                        cell(v)
                        for v in [
                            submission["receipt"],
                            snapshot["pupil"]["name"],
                            snapshot["pupil"]["class"],
                            snapshot["assignment"]["title"],
                            snapshot["assignment"]["version"],
                            submission["contentRevision"],
                            submission["createdAt"],
                            question["text"],
                            "\n".join(
                                sentence["text"] for sentence in question["sentences"]
                            ),
                        ]
                    ]
                )
        return Response(
            content=b"\xef\xbb\xbf" + output.getvalue().encode("utf-8"),
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="apni-kalam-class-records.csv"'
            },
        )

    @app.get("/api/teacher/assignments")
    def assignments(request: Request):
        teacher(request)
        return store.classroom()["assignments"]

    @app.get("/api/teacher/pupils")
    def pupils(request: Request):
        teacher(request)
        return store.classroom()["pupils"]

    @app.post("/api/teacher/pupils")
    def new_pupil(body: dict, request: Request):
        teacher(request)
        return store.pupil(body)

    @app.post("/api/teacher/assignments")
    def new_assignment(body: dict, request: Request):
        teacher(request)
        return store.assignment(body)

    @app.get("/teacher/print/{id}", response_class=HTMLResponse)
    def print_answer(id: str, request: Request):
        teacher(request)
        s = store.submission(id)
        snap = s["snapshot"]

        def esc(value):
            return html.escape(str(value))

        sections = []
        for i, q in enumerate(snap["questions"], 1):
            answer = "\n".join(x["text"] for x in q["sentences"]) or "— उत्तर खाली —"
            sections.append(
                f'<section><h2 lang="{esc(snap.get("language", content_language(q["text"], {})))}">{i}. {esc(q["text"])}</h2><p class="answer" lang="{esc("hi-Latn" if any(x.get("pronunciation") for x in q["sentences"]) else content_language(answer, {}))}">{esc(answer)}</p></section>'
            )
        dt = (
            datetime.fromisoformat(s["createdAt"])
            .astimezone(ZoneInfo("Asia/Kolkata"))
            .strftime("%d %b %Y, %I:%M %p IST")
        )
        return (
            '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Submitted answer - Apni Kalam</title><link rel="stylesheet" href="/styles.css"><link rel="stylesheet" href="/print.css"><script type="module" src="/display-settings.js"></script><script src="/print.js" defer></script><main class="paper"><nav><a href="/teacher">Inbox</a> <button id="print">Print / PDF</button></nav><h1 lang="'
            + content_language(snap["assignment"]["title"], {})
            + '">'
            + esc(snap["assignment"]["title"])
            + "</h1><p>"
            + esc(snap["pupil"]["name"])
            + " · Class "
            + esc(snap["pupil"]["class"])
            + " · "
            + esc(dt)
            + "</p><p>Receipt "
            + esc(s["receipt"])
            + " · Assignment version "
            + str(snap["assignment"]["version"])
            + " · Content revision "
            + str(s["contentRevision"])
            + "</p>"
            + "".join(sections)
            + '<section id="teacher-feedback" class="feedback-panel" data-receipt="'
            + esc(s["id"])
            + '"><h2 lang="en">Teacher notes</h2><p lang="en">Separate feedback. These notes never change the frozen answer or its hash.</p><div id="teacher-note-list"></div><p id="teacher-note-status" role="status" lang="en"></p><form id="teacher-note-form"><label for="teacher-note-text" lang="en">Add a written note (up to 500 characters)</label><textarea id="teacher-note-text" maxlength="500" required></textarea><button id="teacher-note-save" disabled lang="en">Save separate note</button></form></section><script type="module" src="/teacher-feedback.js"></script>'
            + "<footer>Student-approved answer · Snapshot SHA-256: <small>"
            + esc(s["sha256"])
            + "</small></footer></main></html>"
        )

    @app.get("/")
    def root():
        return FileResponse(WEB / "index.html")

    @app.get("/teacher")
    def teacher_page():
        return FileResponse(WEB / "teacher.html")

    app.mount("/", StaticFiles(directory=WEB), name="static")
    return app


app = create_app()
