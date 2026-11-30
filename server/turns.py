"""Authoritative turn reducer. No recognition, generation or correction here."""

import copy
import hashlib
import json
import re
import uuid
import unicodedata
from .language import (
    Guide,
    guide,
    language,
    content_language,
    recognised_text,
    romanize,
    LANGUAGES,
)
from .words import (
    normal,
    tokens,
    replace_span,
    inspect_text,
    inspect_segments,
    compose,
    number,
    command,
    command_like,
    dictation_literal,
    confirmation,
    MENUS,
    PROMPTS,
    ALPHABETS,
)


class Conflict(Exception):
    pass


class Refusal(Conflict):
    """A current, valid turn whose requested operation is unavailable."""


MENU_MODES = {"words", "sentences", "glossary", "spelling"}

CAPTURE_PURPOSES = {
    "idle": "dictation",
    "rejected": "dictation",
    "replacement": "replacement",
    "spelling": "menu_reply",
    "words": "menu_reply",
    "sentences": "menu_reply",
    "glossary": "menu_reply",
    "awaiting_reply": "confirmation",
}


def uid():
    return str(uuid.uuid4())


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fresh(d):
    d["nonce"] = uid()
    d["replyPaused"] = False
    d["unknowns"] = 0
    if d.get("proposal"):
        d["proposal"]["promptNonce"] = uid()
        d["proposal"]["replyNonce"] = None


def initial(id, pupil, assignment):
    d = {
        "id": id,
        "pupil": pupil,
        "assignment": assignment,
        "turnSeq": 0,
        "contentRevision": 0,
        "question": 0,
        "sentences": [],
        "revisions": [],
        "proposal": None,
        "mode": "idle",
        "targetId": None,
        "selection": None,
        "page": 0,
        "alphabet": "letters",
        "pieces": [],
        "receipt": None,
        "unknowns": 0,
        "speech": [],
        "readbackEnabled": False,
    }
    fresh(d)
    say(d, question_speech(d))
    return d


def question(d):
    return d["assignment"]["questions"][d["question"]]


def question_speech(d, q=None):
    q = q or question(d)
    if language(d) == "hi-Latn" and q.get("translations", {}).get("hi"):
        return Guide(q["text"], q["translations"]["hi"], "hi")
    return q["text"]


def literal_speech(d, text, raw=None):
    if isinstance(raw, str):
        raw = normal(dictation_literal(raw) or raw)
    if (
        language(d) == "hi-Latn"
        and isinstance(raw, str)
        and re.search(r"[\u0900-\u097f]", raw)
        and romanize(raw) == text
    ):
        return Guide(text, raw, "hi")
    return text


def say(d, *texts):
    d["speech"] = [
        t
        if isinstance(t, dict)
        else {
            "id": hashlib.sha256(
                (
                    getattr(t, "lang", content_language(t, d))
                    + ":"
                    + getattr(t, "spoken", t)
                ).encode()
            ).hexdigest(),
            "text": str(t),
            "spokenText": getattr(t, "spoken", str(t)),
            "language": getattr(t, "lang", content_language(t, d)),
        }
        for t in texts
        if t
    ]


def target(d):
    p = d.get("proposal")
    if p and p["kind"] in ["save", "replace"]:
        return {"id": p.get("targetId"), "text": p["text"], "pending": True}
    candidates = [s for s in d["sentences"] if s["question"] == d["question"]]
    return next(
        (s for s in candidates if s["id"] == d["targetId"]),
        candidates[-1] if candidates else None,
    )


def require_target(d):
    t = target(d)
    if not t:
        raise Conflict(guide(d, "पहले एक वाक्य लिखिए"))
    return t


def require_settled(d):
    if d["proposal"] or d["mode"] not in ["idle", "sentences"]:
        raise Conflict(guide(d, "पहले लंबित बदलाव पूरा करें या रद्द करें"))


def readback_enabled(d):
    return d.get("readbackEnabled", False) is True


def stage_proposal(d, force_readback=False):
    fresh(d)
    if readback_enabled(d) or force_readback:
        d["mode"] = "reading_back"
        narrate(d)
    else:
        d["mode"] = "awaiting_reply"
        d["proposal"]["replyNonce"] = uid()
        d["nonce"] = d["proposal"]["replyNonce"]
        say(
            d,
            guide(
                d,
                "Your copy is ready. Check it, then confirm when ready."
                if d["proposal"]["kind"] == "submit"
                else "Check the proposed change, then choose whether to keep it.",
            ),
        )


def proposal(d, kind, text="", **extra):
    p = {
        "id": uid(),
        "kind": kind,
        "text": text,
        "promptNonce": uid(),
        "replyNonce": None,
        **extra,
    }
    d["proposal"] = p
    stage_proposal(d)


def narrate(d):
    p = d["proposal"]
    kind = p["kind"]
    if kind == "submit":
        speech = []
        for q in p["snapshot"]["questions"]:
            speech.append(
                Guide(q["text"], q["spokenText"], q["speechLanguage"])
                if q.get("spokenText")
                else q["text"]
            )
            speech.extend(
                [
                    literal_speech(d, s["text"], s.get("pronunciation"))
                    for s in q["sentences"]
                ]
                or [guide(d, "इस प्रश्न का उत्तर खाली है।")]
            )
        say(d, *speech, guide(d, PROMPTS["submit"]))
    else:
        notes = []
        if kind == "replace":
            notes += [
                guide(d, "पहले: {text}", text=p["before"]),
                guide(d, "अब: {text}", text=p["text"]),
                *inspect_segments(p.get("replacement", ""), language=language(d)),
            ]
        else:
            notes += [
                literal_speech(d, p["text"], p.get("raw"))
                or guide(d, "बदलाव वापस होगा")
            ]
        say(d, *notes, guide(d, PROMPTS.get(kind, PROMPTS["save"])))


def make_snapshot(d):
    return {
        "pupil": d["pupil"],
        "assignment": {
            k: d["assignment"][k] for k in ["id", "title", "subject", "version"]
        },
        "contentRevision": d["contentRevision"],
        "language": language(d),
        "questions": [
            {
                "text": q["text"],
                "spokenText": getattr(question_speech(d, q), "spoken", q["text"]),
                "speechLanguage": getattr(
                    question_speech(d, q), "lang", content_language(q["text"], d)
                ),
                "sentences": [
                    copy.deepcopy(s) for s in d["sentences"] if s["question"] == i
                ],
            }
            for i, q in enumerate(d["assignment"]["questions"])
        ],
    }


def undo_description(d, before, after):
    previous = {s["id"]: s for s in before}
    current = {s["id"]: s for s in after}
    parts = []
    for s in before + after:
        key = s["id"]
        if previous.get(key) == current.get(key) or any(p[0] == key for p in parts):
            continue
        new = previous.get(key)
        old = current.get(key)
        reference = old or new
        siblings = [
            x
            for x in (after if old else before)
            if x["question"] == reference["question"]
        ]
        ordinal = next(i for i, x in enumerate(siblings, 1) if x["id"] == key)
        text = (
            f"प्रश्न {reference['question'] + 1}, वाक्य {ordinal}। अभी: "
            + (old["text"] if old else "खाली")
            + " । वापस लेने पर: "
            + (new["text"] if new else "यह वाक्य हटेगा")
        )
        if language(d) == "en":
            text = (
                f"Question {reference['question'] + 1}, sentence {ordinal}. Now: "
                + (old["text"] if old else "empty")
                + ". After undo: "
                + (new["text"] if new else "sentence removed")
            )
        parts.append((key, text))
    return " । ".join(p[1] for p in parts)


def undo_history(d):
    if "undoStack" in d:
        return list(d["undoStack"])
    stack = []
    for revision in d.get("revisions", []):
        if revision["operation"] == "undo":
            if stack:
                stack.pop()
        else:
            stack.append(revision["revision"])
    return stack


def apply_content(d):
    p = d["proposal"]
    before = copy.deepcopy(d["sentences"])
    undos = undo_history(d)
    if p["kind"] == "undo":
        if not undos or p.get("undoRevision", undos[-1]) != undos[-1]:
            raise Conflict(guide(d, "वापस लेने के लिए कोई बदलाव नहीं है"))
        d["sentences"] = copy.deepcopy(p["restore"])
    elif p["kind"] == "delete":
        d["sentences"] = [s for s in d["sentences"] if s["id"] != p["targetId"]]
    elif p["targetId"]:
        for s in d["sentences"]:
            if s["id"] == p["targetId"]:
                s["text"] = p["text"]
                s.pop("pronunciation", None)
                if isinstance(literal_speech(d, p["text"], p.get("raw")), Guide):
                    s["pronunciation"] = p["raw"]
    else:
        if sum(s["question"] == d["question"] for s in d["sentences"]) >= 100:
            raise Conflict(guide(d, "इस प्रश्न में 100 वाक्य पूरे हैं"))
        sentence = {"id": uid(), "question": d["question"], "text": p["text"]}
        if isinstance(literal_speech(d, p["text"], p.get("raw")), Guide):
            sentence["pronunciation"] = p["raw"]
        d["sentences"].append(sentence)
        d["targetId"] = None
    d["contentRevision"] += 1
    d["receipt"] = None  # Previous immutable receipts remain in the teacher inbox.
    d["revisions"].append(
        {
            "revision": d["contentRevision"],
            "operation": p["kind"],
            "before": before,
            "after": copy.deepcopy(d["sentences"]),
            "raw": p.get("raw"),
            "provenance": p.get("provenance", "literal"),
        }
    )
    d["undoStack"] = (
        undos[:-1] if p["kind"] == "undo" else undos + [d["contentRevision"]]
    )
    d["proposal"] = None
    d["selection"] = None
    d["mode"] = "idle"
    fresh(d)
    say(
        d,
        {
            "delete": guide(d, "वाक्य हटाया गया।"),
            "undo": guide(d, "बदलाव वापस लिया गया।"),
            "replace": guide(d, "सुधार सहेजा गया।"),
        }.get(p["kind"], guide(d, "वाक्य सहेजा गया।")),
    )


def check_binding(d, e):
    p = d.get("proposal")
    if (
        not p
        or d["mode"] != "awaiting_reply"
        or e.get("proposalId") != p["id"]
        or not e.get("replyNonce")
        or e.get("replyNonce") != p["replyNonce"]
    ):
        raise Conflict(guide(d, "नया पाठ सुनें और फिर जवाब दें"))


def menu_speech(d):
    mode = d["mode"]
    start = d["page"] * 5
    if mode == "words":
        items = [
            str(t["number"]) + ". " + t["token"]
            for t in tokens(require_target(d)["text"])
        ]
    elif mode == "sentences":
        items = [
            str(i) + ". " + s["text"]
            for i, s in enumerate(
                [s for s in d["sentences"] if s["question"] == d["question"]], 1
            )
        ]
    elif mode == "glossary":
        items = [
            str(i) + ". " + g["label"] for i, g in enumerate(question(d)["glossary"], 1)
        ]
    elif mode == "spelling":
        items = [
            str(i) + ". " + inspect_text(c, language=language(d))
            for i, c in enumerate(ALPHABETS[d["alphabet"]], 1)
        ]
    else:
        return
    d["menuItems"] = items
    say(d, *items[start : start + 5], guide(d, "नंबर बोलिए। आगे या पीछे से पन्ना बदलें।"))


def range_reply(s):
    whole = number(s)
    if whole is not None:
        return (whole, whole) if whole else None
    parts = re.split(r"\s+(?:से|se|to|through)\s+", s, flags=re.I)
    if len(parts) == 1:
        parts = re.split(r"\s*[–-]\s*", s)
    if len(parts) == 1:
        n = number(s)
        return (n, n) if n else None
    if len(parts) == 2:
        a, b = map(number, parts)
        return (a, b) if a and b else None
    return None


def literal_text(s):
    if not isinstance(s, str):
        raise Conflict("पाठ चाहिए")
    s = normal(s)
    if not 1 <= len(s) <= 500:
        raise Conflict("वाक्य 1 से 500 अक्षरों का होना चाहिए")
    return s


def selected_text(d):
    selection = d.get("selection")
    t = target(d)
    if (
        not selection
        or not t
        or (t["text"], t.get("id")) != (selection["text"], selection["targetId"])
    ):
        return None
    if "literal" in selection:
        return selection["literal"]
    words = tokens(t["text"])
    return t["text"][
        words[selection["first"] - 1]["start"] : words[selection["last"] - 1]["end"]
    ]


def reprompt(d, reason):
    d = copy.deepcopy(d)
    fresh(d)
    if d["mode"] in ["reading_back", "awaiting_reply"] and d["proposal"]:
        stage_proposal(d)
    elif d["mode"] in MENU_MODES:
        menu_speech(d)
        if d["mode"] == "spelling" and d["pieces"]:
            options = [s["text"] for s in d["speech"]]
            say(
                d,
                guide(d, "अब तक लिखे अक्षर।"),
                *inspect_segments("".join(d["pieces"]), language=language(d)),
                *options,
            )
    elif d["mode"] == "replacement":
        selection = selected_text(d)
        say(
            d,
            guide(d, "चुना हुआ पाठ: {text}", text=selection) if selection else "",
            guide(
                d,
                "चुने हुए स्थान के लिए नया शब्द बोलिए। या कलम सूची, या कलम अक्षर से लिखो कहिए।",
            ),
        )
    elif not readback_enabled(d):
        say(d, guide(d, "Say next question or review assignment when you are ready."))
    else:
        say(d, question_speech(d), guide(d, "अपना वाक्य फिर बोलिए।"))
    if reason:
        options = d["speech"]
        say(d, guide(d, reason))
        d["speech"] += options
    return d


def reduce(d, e):
    d = copy.deepcopy(d)
    d.pop("switch", None)
    a = e["action"]
    say(d)
    if a == "resume":
        identity = guide(d, "काम फिर खुला।")
        if d["mode"] in MENU_MODES or d["mode"] == "replacement":
            return reprompt(d, identity)
        fresh(d)
        if d["proposal"]:
            stage_proposal(d)
            say(d, identity, *d["speech"])
        else:
            say(d, identity, question_speech(d))
            d["mode"] = "idle"
    elif a == "readback_setting":
        require_settled(d)
        if not isinstance(e.get("enabled"), bool):
            raise Refusal("Choose whether answer read-back is enabled.")
        d["readbackEnabled"] = e["enabled"]
        fresh(d)
        say(d)
    elif a == "language":
        selected = e.get("language")
        if selected not in LANGUAGES:
            raise Refusal("Choose English, Hindi or Roman Hindi.")
        require_settled(d)
        if selected != language(d):
            # A reviewed copy includes its presented question and language as well as answers.
            d["contentRevision"] += 1
            d["receipt"] = None
        d["language"] = selected
        if d.get("anonymous"):
            for q in d["assignment"]["questions"]:
                q["text"] = q["translations"][selected]
        fresh(d)
        say(d, guide(d, "भाषा बदल गई। सहेजे शब्द नहीं बदले।"), question_speech(d))
    elif a == "reprompt":
        return reprompt(
            d,
            normal(e.get("reason", guide(d, "यह जवाब नहीं लिया गया। फिर प्रयास करें।")))[
                :500
            ],
        )
    elif a == "input_failed":
        if d["mode"] == "awaiting_reply" and d["proposal"]:
            p = d["proposal"]
            return reduce(
                d,
                {
                    "action": "confirm",
                    "proposalId": p["id"],
                    "replyNonce": p["replyNonce"],
                    "yes": None,
                },
            )
        return reprompt(d, guide(d, "आवाज़ समझ नहीं आई। फिर प्रयास करें।"))
    elif a == "readback_done":
        p = d["proposal"]
        if (
            not p
            or d["mode"] != "reading_back"
            or e.get("proposalId") != p["id"]
            or e.get("promptNonce") != p["promptNonce"]
        ):
            raise Conflict(guide(d, "पढ़ना फिर शुरू करें"))
        p["replyNonce"] = uid()
        d["mode"] = "awaiting_reply"
        d["nonce"] = p["replyNonce"]
    elif a == "confirm":
        check_binding(d, e)
        if e.get("yes") is True:
            if d["proposal"]["kind"] == "submit":
                raise Conflict(guide(d, "समीक्षा की जमा क्रिया उपयोग करें"))
            apply_content(d)
        elif e.get("yes") is False:
            p = d["proposal"]
            if p.get("base"):
                d["proposal"] = p["base"]
                stage_proposal(d)
            elif p["kind"] == "replace":
                d["proposal"] = None
                d["mode"] = "replacement"
                fresh(d)
                say(d, guide(d, "सुधार नहीं सहेजा। चुने हुए स्थान के लिए नया शब्द बोलिए।"))
            elif p["kind"] == "save":
                d["mode"] = "rejected"
                fresh(d)
                say(
                    d,
                    guide(
                        d, "फिर बोलिए या कलम शब्द चुनो कहिए। लंबित पाठ अभी सहेजा नहीं गया।"
                    ),
                )
            else:
                d["proposal"] = None
                d["mode"] = "idle"
                fresh(d)
                say(d, guide(d, "रद्द हुआ। उत्तर नहीं बदले।"))
        else:
            d["unknowns"] += 1
            say(d, guide(d, "केवल हाँ या नहीं बोलिए।"))
            if d["unknowns"] >= 2:
                d["replyPaused"] = True
                say(
                    d,
                    guide(d, "जवाब समझ नहीं आया। माइक बंद है। फिर सुनें या जवाब नियंत्रण चुनें।"),
                )
    elif a == "text":
        if d["mode"] in ["replacement", "spelling"]:
            return reduce(d, {**e, "action": "replace"})
        if d["proposal"] and d["mode"] != "rejected":
            raise Conflict(guide(d, "पहले लंबित वाक्य का निर्णय करें"))
        target_id = d["proposal"].get("targetId") if d["proposal"] else None
        text = literal_text(e["text"])
        provenance = e.get("provenance", "typed")
        if not isinstance(provenance, str):
            raise Refusal("Text provenance must be a label.")
        d["selection"] = None
        proposal(
            d,
            "save",
            text,
            targetId=target_id,
            raw=e.get("raw", e["text"]),
            provenance=provenance,
        )
        if not readback_enabled(d) and not provenance.startswith("recovered"):
            apply_content(d)
            say(d, guide(d, "Draft updated. Say next question or review assignment."))
    elif a in ["cancel", "back"]:
        if a == "back" and d["mode"] in ["glossary", "spelling"]:
            d["mode"] = "replacement"
            say(d, guide(d, "नया शब्द बोलिए।"))
        elif a == "back" and d["proposal"]:
            stage_proposal(d)
            return d
        else:
            d["proposal"] = None
            d["selection"] = None
            d["mode"] = "idle"
            say(d, guide(d, "लंबित बदलाव रद्द हुआ। सहेजा पाठ सुरक्षित है।"))
        fresh(d)
    elif a in ["choose_words", "choose_sentence", "glossary", "spell"]:
        if a == "choose_sentence":
            require_settled(d)
            d["mode"] = "sentences"
        else:
            require_target(d)
            if d["proposal"] and d["proposal"]["kind"] not in ["save", "replace"]:
                raise Conflict(guide(d, "पहले लंबित निर्णय पूरा करें"))
            if a in ["glossary", "spell"] and not d["selection"]:
                raise Conflict(guide(d, "पहले शब्द या शब्दों की सीमा चुनें"))
            d["mode"] = {
                "choose_words": "words",
                "glossary": "glossary",
                "spell": "spelling",
            }[a]
            if a == "spell":
                d["pieces"] = []
                d["alphabet"] = (
                    "latin" if language(d) in ["en", "hi-Latn"] else "letters"
                )
        d["page"] = 0
        fresh(d)
        menu_speech(d)
    elif a == "select_sentence":
        require_settled(d)
        if not any(
            s["id"] == e["sentenceId"] and s["question"] == d["question"]
            for s in d["sentences"]
        ):
            raise Conflict(guide(d, "यह वाक्य इस प्रश्न का नहीं है"))
        d["targetId"] = e["sentenceId"]
        d["mode"] = "idle"
        say(d, require_target(d)["text"])
        fresh(d)
    elif a == "select_range":
        if d["mode"] != "words":
            raise Conflict(guide(d, "पहले शब्द सूची खोलें"))
        t = require_target(d)
        first, last = e["first"], e["last"]
        replace_span(t["text"], first, last, "जाँच")
        ts = tokens(t["text"])
        selected = t["text"][ts[first - 1]["start"] : ts[last - 1]["end"]]
        d["selection"] = {
            "first": first,
            "last": last,
            "text": t["text"],
            "targetId": t.get("id"),
            "literal": selected,
        }
        d["mode"] = "replacement"
        fresh(d)
        separators = "".join(
            c for c in selected if c.isspace() or unicodedata.category(c)[0] in "PS"
        )
        say(
            d,
            guide(d, "{first} से {last}: {text}", first=first, last=last, text=selected),
            guide(
                d,
                "अंदर बदलने वाली जगह और चिन्ह: {text}",
                text=inspect_text(separators, language=language(d)),
            )
            if last > first and separators
            else "",
            guide(d, "नया शब्द बोलिए, या कलम सूची, या कलम अक्षर से लिखो कहिए।"),
        )
    elif a == "replace":
        sel = d["selection"]
        t = require_target(d)
        if not sel or t["text"] != sel["text"] or t.get("id") != sel["targetId"]:
            raise Conflict(guide(d, "शब्द फिर चुनें"))
        text = literal_text(e["text"])
        revised = literal_text(replace_span(t["text"], sel["first"], sel["last"], text))
        base = d["proposal"]
        if base and base.get("base"):
            base = base["base"]
        proposal(
            d,
            "replace",
            revised,
            targetId=sel["targetId"],
            before=t["text"],
            replacement=text,
            base=base,
            raw=e.get("raw", e["text"]),
            provenance=e.get("provenance", "literal"),
        )
    elif a == "glossary_pick":
        if d["mode"] != "glossary":
            raise Conflict(guide(d, "पहले शब्द सूची खोलें"))
        options = question(d)["glossary"]
        n = e["number"]
        if not 1 <= n <= len(options):
            raise Conflict(guide(d, "सूची में यह नंबर नहीं है"))
        return reduce(
            d,
            {
                **e,
                "action": "replace",
                "text": options[n - 1]["literal"],
                "provenance": "glossary",
            },
        )
    elif a.startswith("spell_"):
        if d["mode"] != "spelling":
            raise Conflict(guide(d, "पहले अक्षर से लिखो चुनें"))
        if a in ["spell_letters", "spell_marks", "spell_latin", "spell_signs"]:
            d["alphabet"] = a.split("_")[1]
            d["page"] = 0
            menu_speech(d)
        elif a == "spell_piece":
            chars = ALPHABETS[d["alphabet"]]
            n = e["number"]
            if not 1 <= n <= len(chars):
                raise Conflict(guide(d, "अक्षर नंबर सही नहीं है"))
            compose(d["pieces"] + [chars[n - 1]])
            d["pieces"].append(chars[n - 1])
            say(d, *inspect_segments("".join(d["pieces"]), language=language(d)))
        elif a == "spell_pop":
            if d["pieces"]:
                d["pieces"].pop()
            say(
                d,
                *(
                    list(inspect_segments("".join(d["pieces"]), language=language(d)))
                    or [guide(d, "अक्षर खाली हैं")]
                ),
            )
        elif a == "spell_done":
            return reduce(
                d,
                {
                    **e,
                    "action": "replace",
                    "text": compose(d["pieces"]),
                    "provenance": "spelling",
                },
            )
        fresh(d)
    elif a == "inspect":
        t = require_target(d)
        say(d, *inspect_segments(selected_text(d) or t["text"], language=language(d)))
    elif a == "remove_sentence":
        require_settled(d)
        sentence = next(
            (
                s
                for s in d["sentences"]
                if s["id"] == e.get("sentenceId") and s["question"] == d["question"]
            ),
            None,
        )
        if not sentence:
            raise Refusal("That sentence is no longer in this answer.")
        proposal(
            d,
            "delete",
            sentence["text"],
            targetId=sentence["id"],
            provenance="explicit removal",
        )
        apply_content(d)
    elif a == "delete":
        require_settled(d)
        t = require_target(d)
        proposal(d, "delete", t["text"], targetId=t["id"])
    elif a == "undo":
        if d["proposal"]:
            return reduce(d, {**e, "action": "cancel"})
        require_settled(d)
        available = undo_history(d)
        if not available:
            raise Conflict(guide(d, "वापस लेने के लिए कोई बदलाव नहीं है"))
        r = next(r for r in d["revisions"] if r["revision"] == available[-1])
        proposal(
            d,
            "undo",
            undo_description(d, r["before"], d["sentences"]),
            restore=r["before"],
            undoRevision=r["revision"],
        )
        if not readback_enabled(d):
            apply_content(d)
    elif a in ["next_question", "previous_question", "question", "finish_answer"]:
        require_settled(d)
        if (
            a in ["next_question", "finish_answer"]
            and d["question"] == len(d["assignment"]["questions"]) - 1
        ):
            return reduce(d, {**e, "action": "submit"})
        n = (
            e.get("number", 1) - 1
            if a == "question"
            else d["question"] + (1 if a in ["next_question", "finish_answer"] else -1)
        )
        if not 0 <= n < len(d["assignment"]["questions"]):
            raise Conflict(guide(d, "इस दिशा में प्रश्न नहीं है"))
        d["question"] = n
        d["mode"] = "idle"
        d["targetId"] = None
        d["selection"] = None
        fresh(d)
        say(d, question_speech(d))
    elif a == "read_question":
        say(d, question_speech(d))
    elif a == "submit":
        require_settled(d)
        if not d["sentences"]:
            raise Conflict(guide(d, "कम से कम एक वाक्य सहेजें"))
        delivered = d.get("receipt")
        snap = (
            copy.deepcopy(delivered["snapshot"])
            if delivered and delivered.get("contentRevision") == d["contentRevision"]
            else make_snapshot(d)
        )
        proposal(
            d,
            "submit",
            snapshot=snap,
            snapshotHash=hashlib.sha256(canonical(snap).encode()).hexdigest(),
        )
    elif a in ["page_next", "page_previous"]:
        if d["mode"] not in ["words", "sentences", "glossary", "spelling"]:
            raise Conflict(guide(d, "पहले सूची खोलें"))
        n = d["page"] + (1 if a == "page_next" else -1)
        if not 0 <= n < max(1, (len(d.get("menuItems", [])) + 4) // 5):
            raise Conflict(guide(d, "इस दिशा में पन्ना नहीं है"))
        d["page"] = n
        menu_speech(d)
        fresh(d)
    elif a == "repeat":
        if d["mode"] in ["words", "sentences", "glossary", "spelling", "replacement"]:
            return reprompt(d, "")
        elif d["proposal"]:
            stage_proposal(d, force_readback=True)
        elif d["mode"] in ["words", "sentences", "glossary", "spelling"]:
            menu_speech(d)
        else:
            current = target(d)
            if current:
                saved = next(
                    (s for s in d["sentences"] if s["id"] == current["id"]), {}
                )
                say(d, literal_speech(d, current["text"], saved.get("pronunciation")))
            else:
                say(d, question_speech(d))
    elif a == "help":
        from .words import EN_COMMANDS

        say(
            d,
            guide(d, "Say a command on its own. Kalam is optional."),
            *(
                ["Kalam, " + aliases[0] for aliases in EN_COMMANDS.values()]
                if language(d) == "en"
                else [guide(d, i["label"]) for i in MENUS["commands"]]
            ),
        )
    elif a == "switch":
        require_settled(d)
        say(d, guide(d, "विद्यार्थी और काम चुनने के लिए शुरुआत पर लौटें।"))
    else:
        raise Conflict(guide(d, "यह क्रिया उपलब्ध नहीं है"))
    if (
        a in ["inspect", "help", "read_question"]
        and d["proposal"]
        and d["mode"] in ["reading_back", "awaiting_reply", "rejected"]
    ):
        auxiliary = d["speech"]
        stage_proposal(d)
        d["speech"] = auxiliary + d["speech"]
    elif a in ["inspect", "help", "read_question"] and d["mode"] in [
        "words",
        "sentences",
        "glossary",
        "spelling",
        "replacement",
    ]:
        auxiliary = d["speech"]
        d = reprompt(d, "")
        d["speech"] = auxiliary + d["speech"]
    return d


def interpret(d, text, purpose):
    # Audio purpose is bound at upload, never inferred from result arrival.
    literal = (
        dictation_literal(text) if purpose in ["dictation", "replacement"] else None
    )
    if literal is not None:
        return {
            "action": "replace" if purpose == "replacement" else "text",
            "text": recognised_text(d, literal),
            "raw": literal,
            "provenance": "explicit literal recognition",
        }
    cmd = command(text, bare=True)
    if cmd:
        a, arg = cmd
        if a == "send":
            p = d.get("proposal")
            if p and p["kind"] == "submit" and d["mode"] == "awaiting_reply":
                return {
                    "action": "confirm",
                    "yes": True,
                    "proposalId": p["id"],
                    "replyNonce": p["replyNonce"],
                }
            return {"action": "submit"}
        if a == "question":
            return {"action": a, "number": arg}
        if a == "one_replace":
            old, new = arg
            t = require_target(d)
            matches = [
                t["number"] for t in tokens(t["text"]) if t["literal"] == normal(old)
            ]
            if len(matches) != 1:
                return {"action": "choose_words"}
            d1 = reduce(d, {"action": "choose_words"})
            d2 = reduce(
                d1, {"action": "select_range", "first": matches[0], "last": matches[0]}
            )
            return {
                "action": "one_replace_apply",
                "state": reduce(
                    d2,
                    {
                        "action": "replace",
                        "text": new,
                        "raw": text,
                        "provenance": "recognition",
                    },
                ),
            }
        return {"action": a}
    if command_like(text):
        return {
            "action": "reprompt",
            "reason": "I could not match that command. Say next question or review assignment. Your answer was not changed.",
        }
    if purpose == "confirmation":
        p = d["proposal"]
        return {
            "action": "confirm",
            "yes": confirmation(text),
            "proposalId": p["id"] if p else None,
            "replyNonce": p["replyNonce"] if p else None,
        }
    if purpose == "menu_reply":
        if d["mode"] == "spelling":
            letter = re.fullmatch(
                r"(capital|uppercase|lowercase|small)\s+(?:letter\s+)?([a-z])",
                normal(text).strip(" .,!?").casefold(),
            )
            if letter and d["alphabet"] == "latin":
                c = (
                    letter[2].upper()
                    if letter[1] in ["capital", "uppercase"]
                    else letter[2]
                )
                return {
                    "action": "spell_piece",
                    "number": ALPHABETS["latin"].index(c) + 1,
                }
            aliases = [
                c
                for c, names in MENUS["spellingAliases"].items()
                if normal(text).casefold() in [normal(n).casefold() for n in names]
                and c in ALPHABETS[d["alphabet"]]
            ]
            if len(aliases) == 1:
                return {
                    "action": "spell_piece",
                    "number": ALPHABETS[d["alphabet"]].index(aliases[0]) + 1,
                }
        n = number(text)
        if d["mode"] == "words":
            r = range_reply(text)
            if r:
                return {"action": "select_range", "first": r[0], "last": r[1]}
        elif n:
            if d["mode"] == "glossary":
                return {"action": "glossary_pick", "number": n}
            if d["mode"] == "spelling":
                return {"action": "spell_piece", "number": n}
            if d["mode"] == "sentences":
                ss = [s for s in d["sentences"] if s["question"] == d["question"]]
                if 1 <= n <= len(ss):
                    return {"action": "select_sentence", "sentenceId": ss[n - 1]["id"]}
        raise Conflict(guide(d, "नंबर समझ नहीं आया। फिर चुनें।"))
    return {
        "action": "replace" if purpose == "replacement" else "text",
        "text": recognised_text(d, text),
        "raw": text,
        "provenance": "romanized recognition"
        if language(d) == "hi-Latn"
        else "recognition",
    }
