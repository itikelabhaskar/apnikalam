"""Context-bound browser recognition; normal domain turns still own approvals."""

import base64
import binascii
import json
import re
import secrets
import time
from fastapi import HTTPException
from fastapi.responses import Response
from server.db import Conflict
from server.turns import CAPTURE_PURPOSES, readback_enabled
from server.language import language, content_language
from .google_voice import VoiceError, LIVE_MODEL
from .playback import VoicePlayback


def attach_voice(local, voice, budget, actor):
    store = local.state.store
    with store.connection() as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS host_voice_tickets (id TEXT PRIMARY KEY, data TEXT NOT NULL)"
        )
        c.commit()

    @local.exception_handler(VoiceError)
    async def error(request, ex):
        from starlette.responses import JSONResponse

        return JSONResponse(
            {"detail": ex.detail},
            status_code=ex.status,
            headers={"Retry-After": ex.retry_after}
            if ex.retry_after is not None
            else None,
        )

    async def live_token(body: dict):
        draft_id, job_id = body.get("draftId"), body.get("jobId")
        if (
            not isinstance(draft_id, str)
            or not isinstance(job_id, str)
            or not re.fullmatch(r"[a-zA-Z0-9-]{8,100}", job_id)
        ):
            raise HTTPException(422, "A recording and writing session are required")
        d = store.get(draft_id)
        b = body.get("binding")
        if not isinstance(b, dict) or set(b) != {"purpose", "nonce", "baseTurnSeq"}:
            raise HTTPException(422, "A complete recording context is required")
        prior = body.get("priorTicketId")
        if prior:
            t = ticket(prior)
            if (
                t["draftId"] != draft_id
                or t["jobId"] != job_id
                or t["binding"] != b
                or b["purpose"] not in ["dictation", "replacement"]
                or not store.audio_matches(t, d)
            ):
                raise Conflict(
                    "This recording belongs to an earlier context. Keep a copy and record again."
                )
        else:
            if b != {
                "purpose": CAPTURE_PURPOSES.get(d["mode"]),
                "nonce": d["nonce"],
                "baseTurnSeq": d["turnSeq"],
            }:
                raise Conflict(
                    "The question or recording context changed. Read it again before speaking."
                )
        await budget.reserve(actor, "live")
        token = await voice.token(language(d))
        ticket_id = secrets.token_hex(20)
        t = {
            "id": ticket_id,
            "draftId": draft_id,
            "jobId": job_id,
            "binding": b,
            **b,
            "contentRevision": d["contentRevision"],
            "target": store.audio_target(d),
            "question": d["question"],
            "proposalId": (d.get("proposal") or {}).get("id"),
            "readbackEnabled": readback_enabled(d),
            "language": language(d),
            "created": time.time(),
        }
        with store.transaction() as c:
            c.execute(
                "DELETE FROM host_voice_tickets WHERE CAST(json_extract(data,'$.created') AS REAL) < ?",
                (time.time() - 86400,),
            )
            c.execute(
                "INSERT INTO host_voice_tickets VALUES (?,?)",
                (ticket_id, json.dumps(t)),
            )
        return {**token, "ticketId": ticket_id, "jobId": job_id}

    def ticket(id):
        if not isinstance(id, str) or len(id) > 100:
            raise HTTPException(422, "A recording session is required")
        with store.connection() as c:
            row = c.execute(
                "SELECT data FROM host_voice_tickets WHERE id=?", (id,)
            ).fetchone()
        if not row:
            raise Conflict(
                "The live session could not be recovered. Keep the recording and try again."
            )
        return json.loads(row[0])

    async def live_result(body: dict):
        t = ticket(body.get("ticketId"))
        text = body.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise HTTPException(
                422, "No usable final words were returned. Please record again."
            )
        try:
            audio = base64.b64decode(body.get("audio", ""), validate=True)
        except (ValueError, TypeError, binascii.Error):
            raise HTTPException(422, "A valid recording is required") from None
        try:
            existing = store.job(t["draftId"], t["jobId"])
        except Conflict:
            existing = None
        if existing and existing["status"] == "cancelled":
            raise Conflict("This recording was stopped. Record a new reply.")
        if existing and existing["status"] == "ready":
            if existing.get("text") != text:
                raise Conflict(
                    "The finalized words for this recording cannot be changed"
                )
            return existing
        d = store.get(t["draftId"])
        recovered = bool(body.get("recovering"))
        if not store.audio_matches(t, d) or (
            not recovered
            and (t["nonce"] != d["nonce"] or t["baseTurnSeq"] != d["turnSeq"])
        ):
            raise Conflict(
                "The question or text changed after recording. Record a new reply."
            )
        if recovered and t["purpose"] not in ["dictation", "replacement"]:
            raise Conflict(
                "A previous confirmation or menu reply cannot be replayed. Give a fresh reply."
            )
        current = {
            "purpose": t["purpose"],
            "nonce": d["nonce"],
            "baseTurnSeq": d["turnSeq"],
        }
        store.upload(t["draftId"], t["jobId"], current, audio)
        store.finish_job(
            t["jobId"],
            {
                "text": text,
                "raw": text,
                "provider": "Google Live",
                "model": LIVE_MODEL,
                "transcriptSource": "browser-reported finalized transcript",
            },
        )
        # Audio remains in the browser outbox; it does not fill the small DB image.
        with store.transaction() as c:
            row = c.execute(
                "SELECT data FROM jobs WHERE id=?", (t["jobId"],)
            ).fetchone()
            j = json.loads(row[0])
            j.update(t["binding"])
            c.execute(
                "UPDATE jobs SET data=?, audio=NULL WHERE id=?",
                (json.dumps(j), t["jobId"]),
            )
        return store.job(t["draftId"], t["jobId"])

    async def speak(text, lang):
        playback = VoicePlayback(budget.storage, voice, budget, actor)
        return Response(await playback.render(text, lang), media_type="audio/wav")

    async def read(id: str, segmentid: str):
        d = store.get(id)
        s = next((s for s in d["speech"] if s["id"] == segmentid), None)
        if not s:
            raise Conflict("This passage changed. Read it again.")
        return await speak(
            s.get("spokenText", s["text"]),
            s.get("language") or content_language(s["text"], d),
        )

    async def notice(body: dict):
        text = body.get("text")
        if not isinstance(text, str) or not 1 <= len(text) <= 500:
            raise HTTPException(422, "Use a short message")
        return await speak(text, "hi" if re.search("[\u0900-\u097f]", text) else "en")

    async def note(id: str, note_id: str):
        text = store.note_for_draft(id, note_id)["text"]
        return await speak(text, content_language(text, {}))

    # Insert before the domain routes; leave their non-speech contracts intact.
    from fastapi.routing import APIRoute

    local.router.routes[:0] = [
        APIRoute("/api/host/live-token", live_token, methods=["POST"]),
        APIRoute("/api/host/live-result", live_result, methods=["POST"]),
        APIRoute("/api/read/{id}/{segmentid}", read, methods=["GET"]),
        APIRoute("/api/host/speak", notice, methods=["POST"]),
        APIRoute("/api/drafts/{id}/feedback/{note_id}/audio", note, methods=["GET"]),
    ]
