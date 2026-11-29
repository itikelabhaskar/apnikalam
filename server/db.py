"""Only the web process opens SQLite. Every mutation is one immediate transaction."""

import copy
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import zlib
from .turns import (
    Conflict,
    Refusal,
    canonical,
    uid,
    initial,
    reduce,
    check_binding,
    interpret,
    say,
    fresh,
    CAPTURE_PURPOSES,
    reprompt,
    readback_enabled,
)
from .words import normal
from .language import guide, language, recognised_text


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class Capacity(Conflict):
    pass


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as c:
            c.executescript(Path(__file__).with_name("schema.sql").read_text())
            seed = json.loads(
                Path(__file__).with_name("seed.json").read_text(encoding="utf8")
            )
            for table in ["pupils", "assignments"]:
                for v in seed[table]:
                    c.execute(
                        f"INSERT OR IGNORE INTO {table} VALUES (?,?)",
                        (v["id"], canonical(v)),
                    )

    @contextmanager
    def connection(self):
        c = sqlite3.connect(self.path, timeout=20)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    @contextmanager
    def transaction(self):
        with self.connection() as c:
            c.execute("BEGIN IMMEDIATE")
            yield c

    def classroom(self, pupil=None):
        with self.connection() as c:
            result = {
                t: [json.loads(r["data"]) for r in c.execute(f"SELECT data FROM {t}")]
                for t in ["pupils", "assignments"]
            }
            if pupil:
                latest = {}
                for a in result["assignments"]:
                    latest[a["family"]] = max(latest.get(a["family"], 0), a["version"])
                choices = [a for a in result["assignments"] if pupil in a["pupils"]]
                existing = {
                    r["assignment_id"]
                    for r in c.execute(
                        "SELECT assignment_id FROM drafts WHERE pupil_id=?", (pupil,)
                    )
                }
                family_order = {
                    family: i
                    for i, family in enumerate(
                        dict.fromkeys(a["family"] for a in choices)
                    )
                }
                result["assignments"] = sorted(
                    [
                        a
                        for a in choices
                        if a["version"] == latest[a["family"]] or a["id"] in existing
                    ],
                    key=lambda a: (family_order[a["family"]], -a["version"], a["id"]),
                )
            return result

    def draft(self, pupil, assignment):
        with self.transaction() as c:
            p = c.execute("SELECT data FROM pupils WHERE id=?", (pupil,)).fetchone()
            a = c.execute(
                "SELECT data FROM assignments WHERE id=?", (assignment,)
            ).fetchone()
            if not p or not a or pupil not in json.loads(a["data"])["pupils"]:
                raise Conflict("विद्यार्थी को यह काम नहीं दिया गया है")
            row = c.execute(
                "SELECT data FROM drafts WHERE pupil_id=? AND assignment_id=?",
                (pupil, assignment),
            ).fetchone()
            if row:
                return json.loads(row["data"])
            assignment_data = json.loads(a["data"])
            for other in c.execute("SELECT data FROM assignments"):
                candidate = json.loads(other["data"])
                if (
                    candidate["family"] == assignment_data["family"]
                    and candidate["version"] > assignment_data["version"]
                ):
                    raise Conflict("इस काम का नया संस्करण है। आज की सूची फिर खोलें।")
            d = initial(uid(), json.loads(p["data"]), assignment_data)
            if assignment_data["id"] not in ["a1-v1", "a2-v1"]:
                import re

                d["language"] = (
                    "hi"
                    if re.search(
                        r"[\u0900-\u097f]", assignment_data["questions"][0]["text"]
                    )
                    else "en"
                )
            c.execute(
                "INSERT INTO drafts VALUES (?,?,?,?)",
                (d["id"], pupil, assignment, canonical(d)),
            )
            return d

    def workspace(self, draft_id=None):
        """A cookie-bound anonymous exercise; no roster or personal information required."""
        with self.transaction() as c:
            if draft_id:
                row = c.execute(
                    "SELECT data FROM drafts WHERE id=?", (draft_id,)
                ).fetchone()
                if row and json.loads(row["data"]).get("anonymous"):
                    return json.loads(row["data"])
            pupil = {
                "id": uid(),
                "name": "Learner " + uid()[:6],
                "class": "Writing practice",
            }
            assignment = {
                "id": "guided-science-v1",
                "family": "guided-science",
                "version": 1,
                "title": "A little science, in your own words",
                "subject": "Science",
                "pupils": [],
                "questions": [
                    {
                        "text": "How do green plants make their food? Explain in your own words.",
                        "translations": {
                            "en": "How do green plants make their food? Explain in your own words.",
                            "hi": "हरे पौधे अपना भोजन कैसे बनाते हैं? अपने शब्दों में समझाइए।",
                            "hi-Latn": "Hare paudhe apna bhojan kaise banate hain? Apne shabdon mein samjhaiye.",
                        },
                        "glossary": [
                            {"label": "photosynthesis", "literal": "photosynthesis"},
                            {"label": "chlorophyll", "literal": "chlorophyll"},
                            {"label": "carbon dioxide", "literal": "carbon dioxide"},
                        ],
                    }
                ],
            }
            c.execute(
                "INSERT INTO pupils VALUES (?,?)", (pupil["id"], canonical(pupil))
            )
            c.execute(
                "INSERT OR IGNORE INTO assignments VALUES (?,?)",
                (assignment["id"], canonical(assignment)),
            )
            d = initial(uid(), pupil, assignment)
            d.update(language="en", anonymous=True)
            say(d, assignment["questions"][0]["text"])
            c.execute(
                "INSERT INTO drafts VALUES (?,?,?,?)",
                (d["id"], pupil["id"], assignment["id"], canonical(d)),
            )
            return d

    def _get(self, c, id):
        r = c.execute("SELECT data FROM drafts WHERE id=?", (id,)).fetchone()
        if not r:
            raise Conflict("काम नहीं मिला")
        return json.loads(r["data"])

    def get(self, id):
        with self.connection() as c:
            return self._get(c, id)

    def _put(self, c, d):
        c.execute("UPDATE drafts SET data=? WHERE id=?", (canonical(d), d["id"]))

    def _replay(self, c, id, e):
        if not isinstance(e.get("eventId"), str) or not 1 <= len(e["eventId"]) <= 100:
            raise Conflict("eventId आवश्यक है")
        row = c.execute(
            "SELECT * FROM events WHERE draft_id=? AND id=?", (id, e["eventId"])
        ).fetchone()
        if row:
            if row["hash"] != digest(e):
                raise Conflict("इस eventId का पाठ अलग है")
            response = row["response"]
            if isinstance(response, bytes):
                response = zlib.decompress(response)
            return {**json.loads(response), "replayed": True}

    def _record(self, c, id, e, response):
        c.execute(
            "INSERT INTO events VALUES (?,?,?,?)",
            (id, e["eventId"], digest(e), zlib.compress(canonical(response).encode())),
        )

    def _version(self, d, e):
        if e.get("expectedVersion") != d["turnSeq"]:
            raise Conflict("दूसरे पन्ने ने काम बदला। नया पाठ फिर सुनें।")

    def turn(self, id, e, *, replay_only=False):
        if e.get("action") == "one_replace_apply":
            raise Refusal("यह आंतरिक परिणाम सीधे भेजना स्वीकार नहीं है")
        with self.transaction() as c:
            replay = self._replay(c, id, e)
            if replay:
                return replay
            if replay_only:
                raise Conflict("इस जवाब की रसीद नहीं मिली। पाठ फिर सुनें।")
            d = self._get(c, id)
            self._version(d, e)
            action = e
            if e["action"] in ["language", "readback_setting"]:
                active = [
                    json.loads(row["data"])
                    for row in c.execute(
                        "SELECT data FROM jobs WHERE draft_id=?", (id,)
                    )
                ]
                if any(
                    j["status"] in ["queued", "running", "ready", "interrupted"]
                    and not j.get("applied")
                    for j in active
                ):
                    raise Refusal(
                        str(guide(d, "लंबित पाठ या रिकॉर्डिंग के दौरान भाषा नहीं बदल सकती"))
                    )
            if e["action"] == "apply_audio":
                row = c.execute(
                    "SELECT * FROM jobs WHERE id=? AND draft_id=?", (e["jobId"], id)
                ).fetchone()
                if not row:
                    raise Conflict("रिकॉर्डिंग नहीं मिली")
                j = json.loads(row["data"])
                if j["status"] != "ready":
                    raise Conflict("रिकॉर्डिंग तैयार नहीं है")
                if j["applied"]:
                    raise Conflict("रिकॉर्डिंग पहले उपयोग हुई")
                if e.get("recovered") and j["purpose"] in [
                    "confirmation",
                    "menu_reply",
                ]:
                    raise Conflict("पुराना जवाब रद्द हुआ। नया जवाब दें।")
                if j["purpose"] in ["confirmation", "menu_reply"]:
                    if j["nonce"] != d["nonce"] or j["baseTurnSeq"] != d["turnSeq"]:
                        raise Conflict("पुराना जवाब रद्द हुआ। फिर बोलें।")
                elif not self.audio_matches(j, d):
                    raise Conflict("रिकॉर्डिंग के बाद पाठ बदला। फिर बोलें।")
                if j["purpose"] in ["dictation", "replacement"] and (
                    e.get("recovered") or j["baseTurnSeq"] != d["turnSeq"]
                ):
                    # Recovered content can only create a fresh pending proposal, never a command.
                    action = {
                        "action": "replace"
                        if j["purpose"] == "replacement"
                        else "text",
                        "text": recognised_text(d, j["text"]),
                        "raw": j["raw"],
                        "provenance": "recovered recognition",
                    }
                    from .words import command, command_like, dictation_literal

                    if command(j["text"], bare=True) or command_like(j["text"]):
                        action = {
                            "action": "reprompt",
                            "reason": "A retained recording sounded like a command. Say it again in the current turn. Your draft was not changed.",
                        }
                    elif dictation_literal(j["text"]) is not None:
                        literal = dictation_literal(j["text"])
                        action["text"] = recognised_text(d, literal)
                        action["raw"] = literal
                else:
                    try:
                        action = interpret(d, j["text"], j["purpose"])
                    except (
                        Conflict,
                        ValueError,
                        KeyError,
                        TypeError,
                        IndexError,
                    ) as ex:
                        action = {"action": "reprompt", "reason": str(ex)}
                if action["action"] in ["text", "replace"]:
                    action["raw"] = j["raw"]
                elif action["action"] == "one_replace_apply":
                    action["state"]["proposal"]["raw"] = j["raw"]
                j["applied"] = True
                c.execute(
                    "UPDATE jobs SET data=?,audio=NULL WHERE id=?",
                    (canonical(j), j["id"]),
                )
            if (
                action.get("action") == "confirm"
                and action.get("yes") is True
                and (d.get("proposal") or {}).get("kind") == "submit"
            ):
                check_binding(d, action)
                self._deliver(c, d, d["proposal"]["id"])
            elif action["action"] == "one_replace_apply":
                d = action["state"]
            else:
                try:
                    d = reduce(d, action)
                except (Conflict, ValueError, KeyError, TypeError, IndexError) as ex:
                    if action["action"] in ["confirm", "readback_done"]:
                        raise Conflict(str(ex)) from ex
                    if e["action"] == "apply_audio":
                        action = {"action": "reprompt", "reason": str(ex)}
                        d = reprompt(d, str(ex))
                    else:
                        raise Refusal(str(ex)) from ex
            d["turnSeq"] += 1
            self._put(c, d)
            self._record(c, id, e, d)
            if action["action"] == "switch":
                return {**d, "navigation": "picker"}
            return d

    def _deliver(self, c, d, submission_id):
        receipt = self._finalize(c, d, submission_id)
        d["proposal"] = None
        d["mode"] = "idle"
        d["receipt"] = receipt
        fresh(d)
        say(d, guide(d, "टीचर को भेज दिया। रसीद {receipt}", receipt=receipt["receipt"]))
        return receipt

    def _finalize(self, c, d, submission_id):
        p = d["proposal"]
        if p["snapshot"]["contentRevision"] != d["contentRevision"]:
            raise Conflict("पाठ बदला। समीक्षा फिर करें।")
        existing = c.execute(
            "SELECT data FROM submissions WHERE draft_id=? AND content_revision=?",
            (d["id"], d["contentRevision"]),
        ).fetchone()
        if existing:
            receipt = json.loads(existing["data"])
            if receipt["sha256"] != p["snapshotHash"]:
                raise Conflict(
                    "Reviewed copy differs from the existing receipt. Review the current copy again."
                )
            return receipt
        if c.execute(
            "SELECT 1 FROM submissions WHERE id=?", (submission_id,)
        ).fetchone():
            raise Conflict("submissionId पहले उपयोग हुआ")
        s = {
            "id": submission_id,
            "draftId": d["id"],
            "contentRevision": d["contentRevision"],
            "snapshot": copy.deepcopy(p["snapshot"]),
            "sha256": p["snapshotHash"],
            "receipt": "AK-" + uid()[:8].upper(),
            "createdAt": datetime.now(timezone.utc).isoformat(),
        }
        c.execute(
            "INSERT INTO submissions VALUES (?,?,?,?)",
            (s["id"], d["id"], d["contentRevision"], canonical(s)),
        )
        return s

    def submit(self, id, submission_id, e):
        with self.transaction() as c:
            replay = self._replay(c, id, e)
            if replay:
                return replay
            d = self._get(c, id)
            # Different retry IDs for an already delivered revision return its one receipt.
            row = c.execute(
                "SELECT data FROM submissions WHERE draft_id=? AND content_revision=?",
                (id, e.get("contentRevision")),
            ).fetchone()
            if row:
                # A stale retry may acknowledge the old receipt but may not alter
                # a different proposal, even when the content revision is equal.
                p = d.get("proposal") or {}
                if not (
                    e.get("expectedVersion") == d["turnSeq"]
                    and e.get("contentRevision") == d["contentRevision"]
                    and p.get("kind") == "submit"
                    and d["mode"] == "awaiting_reply"
                    and e.get("proposalId") == p["id"]
                    and e.get("replyNonce")
                    and e["replyNonce"] == p["replyNonce"]
                ):
                    result = json.loads(row["data"])
                    self._record(c, id, e, result)
                    return result
            else:
                self._version(d, e)
                check_binding(d, e)
                if (
                    d["proposal"]["kind"] != "submit"
                    or e.get("contentRevision") != d["contentRevision"]
                ):
                    raise Conflict("समीक्षा फिर करें")
            result = self._deliver(c, d, submission_id)
            d["turnSeq"] += 1
            self._put(c, d)
            self._record(c, id, e, result)
            return result

    def submission(self, id):
        with self.connection() as c:
            r = c.execute("SELECT data FROM submissions WHERE id=?", (id,)).fetchone()
            if not r:
                raise Conflict("रसीद नहीं मिली")
            return json.loads(r["data"])

    def submissions(self):
        with self.connection() as c:
            return [
                json.loads(r["data"])
                for r in c.execute("SELECT data FROM submissions ORDER BY rowid DESC")
            ]

    def receipt_notes(self, submission_id):
        self.submission(submission_id)
        with self.connection() as c:
            return [
                json.loads(r["data"])
                for r in c.execute(
                    "SELECT data FROM receipt_notes WHERE submission_id=? ORDER BY rowid",
                    (submission_id,),
                )
            ]

    def add_receipt_note(self, submission_id, event_id, text):
        # Append separately: the approved snapshot, receipt hash and revision never change.
        with self.transaction() as c:
            if not c.execute(
                "SELECT 1 FROM submissions WHERE id=?", (submission_id,)
            ).fetchone():
                raise Conflict("Receipt not found")
            previous = c.execute(
                "SELECT data FROM receipt_notes WHERE id=?", (event_id,)
            ).fetchone()
            if previous:
                note = json.loads(previous["data"])
                if note["submissionId"] != submission_id or note["text"] != text:
                    raise Conflict(
                        "This note operation was already used for different content"
                    )
                return note
            if (
                c.execute(
                    "SELECT count(*) FROM receipt_notes WHERE submission_id=?",
                    (submission_id,),
                ).fetchone()[0]
                >= 100
            ):
                raise Capacity("This receipt already has 100 teacher notes")
            note = {
                "id": event_id,
                "submissionId": submission_id,
                "text": text,
                "createdAt": datetime.now(timezone.utc).isoformat(),
            }
            c.execute(
                "INSERT INTO receipt_notes VALUES (?,?,?)",
                (event_id, submission_id, canonical(note)),
            )
            return note

    def receipts_for_draft(self, draft_id):
        with self.connection() as c:
            return [
                json.loads(r["data"])
                for r in c.execute(
                    "SELECT data FROM submissions WHERE draft_id=? ORDER BY rowid DESC",
                    (draft_id,),
                )
            ]

    def note_for_draft(self, draft_id, note_id):
        with self.connection() as c:
            row = c.execute(
                "SELECT n.data FROM receipt_notes n JOIN submissions s ON s.id=n.submission_id WHERE s.draft_id=? AND n.id=?",
                (draft_id, note_id),
            ).fetchone()
            if not row:
                raise Conflict("Teacher note not found for this draft")
            return json.loads(row["data"])

    def pupil(self, data):
        name = normal(data.get("name", ""))
        cls = normal(data.get("class", ""))
        if not 1 <= len(name) <= 80 or not 1 <= len(cls) <= 20:
            raise Conflict("नाम और कक्षा आवश्यक हैं")
        with self.transaction() as c:
            if c.execute("SELECT count(*) FROM pupils").fetchone()[0] >= 100:
                raise Conflict("अधिकतम 100 विद्यार्थी")
            p = {"id": uid(), "name": name, "class": cls}
            c.execute("INSERT INTO pupils VALUES (?,?)", (p["id"], canonical(p)))
            return p

    def assignment(self, data):
        qs = data.get("questions", [])
        pupils = data.get("pupils", [])
        if not 1 <= len(qs) <= 30 or not pupils:
            raise Conflict("1–30 प्रश्न और विद्यार्थी आवश्यक हैं")
        out = []
        for q in qs:
            text = normal(q.get("text", ""))
            gs = q.get("glossary", [])
            if not 1 <= len(text) <= 1000 or len(gs) > 100:
                raise Conflict("प्रश्न या सूची की सीमा गलत है")
            glossary = []
            for g in gs:
                literal = normal(g["literal"])
                label = normal(g.get("label", literal))
                if not 1 <= len(literal) <= 100 or not 1 <= len(label) <= 200:
                    raise Conflict("सूची का शब्द बहुत लंबा है")
                glossary.append({"literal": literal, "label": label})
            out.append({"text": text, "glossary": glossary})
        with self.transaction() as c:
            for p in pupils:
                if not c.execute("SELECT 1 FROM pupils WHERE id=?", (p,)).fetchone():
                    raise Conflict("विद्यार्थी नहीं मिला")
            family = data.get("family") or uid()
            versions = [
                json.loads(r["data"]) for r in c.execute("SELECT data FROM assignments")
            ]
            v = 1 + max(
                [a["version"] for a in versions if a["family"] == family] or [0]
            )
            a = {
                "id": uid(),
                "family": family,
                "version": v,
                "title": normal(data["title"]),
                "subject": normal(data["subject"]),
                "questions": out,
                "pupils": pupils,
            }
            if not 1 <= len(a["title"]) <= 120 or not 1 <= len(a["subject"]) <= 80:
                raise Conflict("शीर्षक और विषय चाहिए")
            c.execute("INSERT INTO assignments VALUES (?,?)", (a["id"], canonical(a)))
            return a

    @staticmethod
    def audio_target(d):
        from .turns import target

        selection = d.get("selection")
        if selection:
            selection = {k: v for k, v in selection.items() if k != "literal"}
        return {"target": target(d), "selection": selection}

    def audio_matches(self, j, d):
        if (
            j["contentRevision"] != d["contentRevision"]
            or ("readbackEnabled" in j and j["readbackEnabled"] != readback_enabled(d))
            or j.get("language", "hi") != language(d)
            or j["target"] != self.audio_target(d)
            or j["question"] != d["question"]
            or CAPTURE_PURPOSES.get(d["mode"]) != j["purpose"]
        ):
            return False
        pending = (d.get("proposal") or {}).get("id")
        if "proposalId" in j:
            return j["proposalId"] == pending
        # A historical job did not record proposal identity. A matching turn
        # proves its original binding without guessing between identical drafts.
        return not pending or j["baseTurnSeq"] == d["turnSeq"]

    def upload(self, id, job_id, binding, audio):
        from .audio import validate_wav

        try:
            metrics = validate_wav(audio)
        except ValueError as ex:
            raise Refusal(str(ex)) from ex
        sha = hashlib.sha256(audio).hexdigest()
        with self.transaction() as c:
            row = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row:
                j = json.loads(row["data"])
                if row["draft_id"] != id:
                    raise Conflict("रिकॉर्डिंग दूसरे काम की है")
                if j["status"] == "cancelled" and j.get("sha256") is None:
                    return j
                if (
                    row["draft_id"] != id
                    or j["sha256"] != sha
                    or any(
                        j[k] != binding.get(k)
                        for k in ["purpose", "nonce", "baseTurnSeq"]
                    )
                ):
                    raise Conflict("रिकॉर्डिंग ID का उपयोग दूसरे पाठ के लिए हुआ है")
                if j["status"] not in ["interrupted", "failed"]:
                    return j
            d = self._get(c, id)
            if row and not self.audio_matches(j, d):
                raise Conflict("रिकॉर्डिंग का पुराना प्रश्न या पाठ बदल गया। फिर रिकॉर्ड करें।")
            purpose = binding.get("purpose")
            if purpose not in [
                "dictation",
                "replacement",
                "menu_reply",
                "confirmation",
            ]:
                raise Conflict("रिकॉर्डिंग का उद्देश्य गलत है")
            if not row:
                if (
                    binding.get("nonce") != d["nonce"]
                    or binding.get("baseTurnSeq") != d["turnSeq"]
                ):
                    raise Conflict("माइक फिर खोलें। यह पुराना जवाब है।")
                if CAPTURE_PURPOSES.get(d["mode"]) != purpose:
                    raise Conflict("इस समय यह रिकॉर्डिंग नहीं ली जा सकती")
            for r in c.execute("SELECT data FROM jobs WHERE draft_id=?", (id,)):
                active = json.loads(r["data"])
                if active["id"] != job_id and active["status"] in ["queued", "running"]:
                    raise Conflict("एक रिकॉर्डिंग पहले से चल रही है। रोकें या प्रतीक्षा करें।")
            active_count = sum(
                json.loads(r["data"])["status"] in ["queued", "running"]
                for r in c.execute("SELECT data FROM jobs")
            )
            if active_count >= 2:
                raise Capacity("आवाज़ की दो क्रियाएँ चल रही हैं। थोड़ी देर बाद फिर बोलें।")
            original = j if row else None
            j = {
                "id": job_id,
                "draftId": id,
                "sha256": sha,
                **binding,
                "status": "queued",
                "contentRevision": d["contentRevision"],
                "target": self.audio_target(d),
                "question": d["question"],
                "proposalId": (d.get("proposal") or {}).get("id"),
                "readbackEnabled": readback_enabled(d),
                "language": language(d),
                "applied": False,
                "metrics": metrics,
            }
            if original:
                for key in ["contentRevision", "target", "question"]:
                    j[key] = original[key]
            c.execute(
                "INSERT OR REPLACE INTO jobs VALUES (?,?,?,?)",
                (job_id, id, canonical(j), audio),
            )
            return j

    def job(self, id, job_id):
        with self.connection() as c:
            r = c.execute(
                "SELECT data FROM jobs WHERE id=? AND draft_id=?", (job_id, id)
            ).fetchone()
            if not r:
                raise Conflict("रिकॉर्डिंग नहीं मिली")
            return json.loads(r["data"])

    def start_job(self, job_id):
        with self.transaction() as c:
            r = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not r:
                return None
            j = json.loads(r["data"])
            if j["status"] != "queued":
                return None
            j["status"] = "running"
            c.execute("UPDATE jobs SET data=? WHERE id=?", (canonical(j), job_id))
            return (j, bytes(r["audio"]))

    def finish_job(self, job_id, result=None, error=None, *, retryable=False):
        with self.transaction() as c:
            r = c.execute("SELECT data FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not r:
                return False
            j = json.loads(r["data"])
            if j["status"] not in ["running", "queued"]:
                return False
            j.update(result or {})
            j["status"] = "interrupted" if retryable else "failed" if error else "ready"
            j["error"] = error
            c.execute("UPDATE jobs SET data=? WHERE id=?", (canonical(j), job_id))
            return True

    def cancel_job(self, id, job_id):
        with self.transaction() as c:
            self._get(c, id)
            r = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not r:
                j = {
                    "id": job_id,
                    "draftId": id,
                    "status": "cancelled",
                    "sha256": None,
                    "applied": False,
                }
                c.execute(
                    "INSERT INTO jobs VALUES (?,?,?,NULL)", (job_id, id, canonical(j))
                )
                return j
            if r["draft_id"] != id:
                raise Conflict("रिकॉर्डिंग दूसरे काम की है")
            j = json.loads(r["data"])
            j["status"] = "cancelled"
            c.execute(
                "UPDATE jobs SET data=?,audio=NULL WHERE id=?", (canonical(j), job_id)
            )
            return j

    def interrupt_jobs(self):
        with self.transaction() as c:
            for r in c.execute("SELECT * FROM jobs").fetchall():
                j = json.loads(r["data"])
                if j["status"] in ["queued", "running"]:
                    j["status"] = "interrupted"
                    c.execute(
                        "UPDATE jobs SET data=? WHERE id=?", (canonical(j), j["id"])
                    )
