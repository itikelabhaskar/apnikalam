"""Authoritative turn reducer. No recognition, generation or correction here."""

import copy
import hashlib
import json
import re
import uuid
import unicodedata
from .words import (
    normal,
    tokens,
    replace_span,
    inspect_text,
    inspect_segments,
    compose,
    number,
    command,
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
    }
    fresh(d)
    say(d, question(d)["text"])
    return d


def question(d):
    return d["assignment"]["questions"][d["question"]]


def say(d, *texts):
    d["speech"] = [
        {"id": hashlib.sha256(t.encode()).hexdigest(), "text": t} for t in texts if t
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
        raise Conflict("पहले एक वाक्य लिखिए")
    return t


def require_settled(d):
    if d["proposal"] or d["mode"] not in ["idle", "sentences"]:
        raise Conflict("पहले लंबित बदलाव पूरा करें या रद्द करें")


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
    d["mode"] = "reading_back"
    d["unknowns"] = 0
    d["replyPaused"] = False
    d["nonce"] = uid()
    narrate(d)


def narrate(d):
    p = d["proposal"]
    kind = p["kind"]
    if kind == "submit":
        speech = []
        for q in p["snapshot"]["questions"]:
            speech.append(q["text"])
            speech.extend(
                [s["text"] for s in q["sentences"]] or ["इस प्रश्न का उत्तर खाली है।"]
            )
        say(d, *speech, PROMPTS["submit"])
    else:
        notes = []
        if kind == "replace":
            notes += [
                "पहले: " + p["before"],
                "अब: " + p["text"],
                *inspect_segments(p.get("replacement", "")),
            ]
        else:
            notes += [p["text"] or "बदलाव वापस होगा"]
        if re.search("[A-Za-z]", p["text"]):
            notes += ["इस वाक्य में अंग्रेज़ी अक्षर भी हैं।"]
        say(d, *notes, PROMPTS.get(kind, PROMPTS["save"]))


def make_snapshot(d):
    return {
        "pupil": d["pupil"],
        "assignment": {
            k: d["assignment"][k] for k in ["id", "title", "subject", "version"]
        },
        "contentRevision": d["contentRevision"],
        "questions": [
            {
                "text": q["text"],
                "sentences": [
                    copy.deepcopy(s) for s in d["sentences"] if s["question"] == i
                ],
            }
            for i, q in enumerate(d["assignment"]["questions"])
        ],
    }


def undo_description(before, after):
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
        parts.append((key, text))
    return " । ".join(p[1] for p in parts)


def apply_content(d):
    p = d["proposal"]
    before = copy.deepcopy(d["sentences"])
    if p["kind"] == "undo":
        d["sentences"] = copy.deepcopy(p["restore"])
    elif p["kind"] == "delete":
        d["sentences"] = [s for s in d["sentences"] if s["id"] != p["targetId"]]
    elif p["targetId"]:
        for s in d["sentences"]:
            if s["id"] == p["targetId"]:
                s["text"] = p["text"]
    else:
        if sum(s["question"] == d["question"] for s in d["sentences"]) >= 100:
            raise Conflict("इस प्रश्न में 100 वाक्य पूरे हैं")
        d["sentences"].append(
            {"id": uid(), "question": d["question"], "text": p["text"]}
        )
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
    d["proposal"] = None
    d["selection"] = None
    d["mode"] = "idle"
    fresh(d)
    say(
        d,
        {
            "delete": "वाक्य हटाया गया।",
            "undo": "बदलाव वापस लिया गया।",
            "replace": "सुधार सहेजा गया।",
        }.get(p["kind"], "वाक्य सहेजा गया।"),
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
        raise Conflict("नया पाठ सुनें और फिर जवाब दें")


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
            str(i) + ". " + inspect_text(c)
            for i, c in enumerate(ALPHABETS[d["alphabet"]], 1)
        ]
    else:
        return
    d["menuItems"] = items
    say(d, *items[start : start + 5], "नंबर बोलिए। आगे या पीछे से पन्ना बदलें।")


def range_reply(s):
    parts = re.split(r"\s+(?:से|se)\s+|\s*[–-]\s*", s)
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
        d["mode"] = "reading_back"
        narrate(d)
    elif d["mode"] in MENU_MODES:
        menu_speech(d)
        if d["mode"] == "spelling" and d["pieces"]:
            options = [s["text"] for s in d["speech"]]
            say(d, "अब तक लिखे अक्षर।", *inspect_segments("".join(d["pieces"])), *options)
    elif d["mode"] == "replacement":
        selection = selected_text(d)
        say(
            d,
            "चुना हुआ पाठ: " + selection if selection else "",
            "चुने हुए स्थान के लिए नया शब्द बोलिए। या कलम सूची, या कलम अक्षर से लिखो कहिए।",
        )
    else:
        say(d, question(d)["text"], "अपना वाक्य फिर बोलिए।")
    if reason:
        d["speech"] = [
            {"id": hashlib.sha256(reason.encode()).hexdigest(), "text": reason}
        ] + d["speech"]
    return d


def reduce(d, e):
    d = copy.deepcopy(d)
    d.pop("switch", None)
    a = e["action"]
    say(d)
    if a == "resume":
        identity = f"{d['pupil']['name']}। {d['assignment']['title']}। संस्करण {d['assignment']['version']}। काम फिर खुला।"
        if d["mode"] in MENU_MODES or d["mode"] == "replacement":
            return reprompt(d, identity)
        fresh(d)
        if d["proposal"]:
            d["mode"] = "reading_back"
            narrate(d)
            say(d, identity, *(s["text"] for s in d["speech"]))
        else:
            say(d, identity, question(d)["text"])
            d["mode"] = "idle"
    elif a == "reprompt":
        return reprompt(
            d, normal(e.get("reason", "यह जवाब नहीं लिया गया। फिर प्रयास करें।"))[:500]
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
        return reprompt(d, "आवाज़ समझ नहीं आई। फिर प्रयास करें।")
    elif a == "readback_done":
        p = d["proposal"]
        if (
            not p
            or d["mode"] != "reading_back"
            or e.get("proposalId") != p["id"]
            or e.get("promptNonce") != p["promptNonce"]
        ):
            raise Conflict("पढ़ना फिर शुरू करें")
        p["replyNonce"] = uid()
        d["mode"] = "awaiting_reply"
        d["nonce"] = p["replyNonce"]
    elif a == "confirm":
        check_binding(d, e)
        if e.get("yes") is True:
            if d["proposal"]["kind"] == "submit":
                raise Conflict("समीक्षा की जमा क्रिया उपयोग करें")
            apply_content(d)
        elif e.get("yes") is False:
            p = d["proposal"]
            if p.get("base"):
                d["proposal"] = p["base"]
                d["mode"] = "reading_back"
                fresh(d)
                narrate(d)
            elif p["kind"] == "replace":
                d["proposal"] = None
                d["mode"] = "replacement"
                fresh(d)
                say(d, "सुधार नहीं सहेजा। चुने हुए स्थान के लिए नया शब्द बोलिए।")
            elif p["kind"] == "save":
                d["mode"] = "rejected"
                fresh(d)
                say(d, "फिर बोलिए या कलम शब्द चुनो कहिए। लंबित पाठ अभी सहेजा नहीं गया।")
            else:
                d["proposal"] = None
                d["mode"] = "idle"
                fresh(d)
                say(d, "रद्द हुआ। उत्तर नहीं बदले।")
        else:
            d["unknowns"] += 1
            say(d, "केवल हाँ या नहीं बोलिए।")
            if d["unknowns"] >= 2:
                d["replyPaused"] = True
                say(d, "जवाब समझ नहीं आया। माइक बंद है। फिर सुनें या जवाब नियंत्रण चुनें।")
    elif a == "text":
        if d["mode"] in ["replacement", "spelling"]:
            return reduce(d, {**e, "action": "replace"})
        if d["proposal"] and d["mode"] != "rejected":
            raise Conflict("पहले लंबित वाक्य का निर्णय करें")
        target_id = d["proposal"].get("targetId") if d["proposal"] else None
        text = literal_text(e["text"])
        d["selection"] = None
        proposal(
            d,
            "save",
            text,
            targetId=target_id,
            raw=e.get("raw", e["text"]),
            provenance=e.get("provenance", "typed"),
        )
    elif a in ["cancel", "back"]:
        if a == "back" and d["mode"] in ["glossary", "spelling"]:
            d["mode"] = "replacement"
            say(d, "नया शब्द बोलिए।")
        elif a == "back" and d["proposal"]:
            d["mode"] = "reading_back"
            fresh(d)
            narrate(d)
        else:
            d["proposal"] = None
            d["selection"] = None
            d["mode"] = "idle"
            say(d, "लंबित बदलाव रद्द हुआ। सहेजा पाठ सुरक्षित है।")
        fresh(d)
    elif a in ["choose_words", "choose_sentence", "glossary", "spell"]:
        if a == "choose_sentence":
            require_settled(d)
            d["mode"] = "sentences"
        else:
            require_target(d)
            if d["proposal"] and d["proposal"]["kind"] not in ["save", "replace"]:
                raise Conflict("पहले लंबित निर्णय पूरा करें")
            if a in ["glossary", "spell"] and not d["selection"]:
                raise Conflict("पहले शब्द या शब्दों की सीमा चुनें")
            d["mode"] = {
                "choose_words": "words",
                "glossary": "glossary",
                "spell": "spelling",
            }[a]
            if a == "spell":
                d["pieces"] = []
        d["page"] = 0
        fresh(d)
        menu_speech(d)
    elif a == "select_sentence":
        require_settled(d)
        if not any(
            s["id"] == e["sentenceId"] and s["question"] == d["question"]
            for s in d["sentences"]
        ):
            raise Conflict("यह वाक्य इस प्रश्न का नहीं है")
        d["targetId"] = e["sentenceId"]
        d["mode"] = "idle"
        say(d, require_target(d)["text"])
        fresh(d)
    elif a == "select_range":
        if d["mode"] != "words":
            raise Conflict("पहले शब्द सूची खोलें")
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
            f"{first} से {last}: " + selected,
            "अंदर बदलने वाली जगह और चिन्ह: " + inspect_text(separators)
            if last > first and separators
            else "",
            "नया शब्द बोलिए, या कलम सूची, या कलम अक्षर से लिखो कहिए।",
        )
    elif a == "replace":
        sel = d["selection"]
        t = require_target(d)
        if not sel or t["text"] != sel["text"] or t.get("id") != sel["targetId"]:
            raise Conflict("शब्द फिर चुनें")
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
            raise Conflict("पहले शब्द सूची खोलें")
        options = question(d)["glossary"]
        n = e["number"]
        if not 1 <= n <= len(options):
            raise Conflict("सूची में यह नंबर नहीं है")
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
            raise Conflict("पहले अक्षर से लिखो चुनें")
        if a in ["spell_letters", "spell_marks", "spell_latin", "spell_signs"]:
            d["alphabet"] = a.split("_")[1]
            d["page"] = 0
            menu_speech(d)
        elif a == "spell_piece":
            chars = ALPHABETS[d["alphabet"]]
            n = e["number"]
            if not 1 <= n <= len(chars):
                raise Conflict("अक्षर नंबर सही नहीं है")
            compose(d["pieces"] + [chars[n - 1]])
            d["pieces"].append(chars[n - 1])
            say(d, *inspect_segments("".join(d["pieces"])))
        elif a == "spell_pop":
            if d["pieces"]:
                d["pieces"].pop()
            say(d, *(list(inspect_segments("".join(d["pieces"]))) or ["अक्षर खाली हैं"]))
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
        say(d, *inspect_segments(selected_text(d) or t["text"]))
    elif a == "delete":
        require_settled(d)
        t = require_target(d)
        proposal(d, "delete", t["text"], targetId=t["id"])
    elif a == "undo":
        if d["proposal"]:
            return reduce(d, {**e, "action": "cancel"})
        require_settled(d)
        if not d["revisions"]:
            raise Conflict("वापस लेने के लिए कोई बदलाव नहीं है")
        r = d["revisions"][-1]
        proposal(
            d,
            "undo",
            undo_description(r["before"], d["sentences"]),
            restore=r["before"],
        )
    elif a in ["next_question", "previous_question", "question"]:
        require_settled(d)
        n = (
            e.get("number", 1) - 1
            if a == "question"
            else d["question"] + (1 if a == "next_question" else -1)
        )
        if not 0 <= n < len(d["assignment"]["questions"]):
            raise Conflict("इस दिशा में प्रश्न नहीं है")
        d["question"] = n
        d["mode"] = "idle"
        d["targetId"] = None
        d["selection"] = None
        fresh(d)
        say(d, question(d)["text"])
    elif a == "read_question":
        say(d, question(d)["text"])
    elif a == "submit":
        require_settled(d)
        if not d["sentences"]:
            raise Conflict("कम से कम एक वाक्य सहेजें")
        snap = make_snapshot(d)
        proposal(
            d,
            "submit",
            snapshot=snap,
            snapshotHash=hashlib.sha256(canonical(snap).encode()).hexdigest(),
        )
    elif a in ["page_next", "page_previous"]:
        if d["mode"] not in ["words", "sentences", "glossary", "spelling"]:
            raise Conflict("पहले सूची खोलें")
        n = d["page"] + (1 if a == "page_next" else -1)
        if not 0 <= n < max(1, (len(d.get("menuItems", [])) + 4) // 5):
            raise Conflict("इस दिशा में पन्ना नहीं है")
        d["page"] = n
        menu_speech(d)
        fresh(d)
    elif a == "repeat":
        if d["mode"] in ["words", "sentences", "glossary", "spelling", "replacement"]:
            return reprompt(d, "")
        elif d["proposal"]:
            d["mode"] = "reading_back"
            fresh(d)
            narrate(d)
        elif d["mode"] in ["words", "sentences", "glossary", "spelling"]:
            menu_speech(d)
        else:
            say(d, require_target(d)["text"] if target(d) else question(d)["text"])
    elif a == "help":
        say(d, "हर आदेश से पहले कलम कहें।", *[i["label"] for i in MENUS["commands"]])
    elif a == "switch":
        require_settled(d)
        say(d, "विद्यार्थी और काम चुनने के लिए शुरुआत पर लौटें।")
    else:
        raise Conflict("यह क्रिया उपलब्ध नहीं है")
    if (
        a in ["inspect", "help", "read_question"]
        and d["proposal"]
        and d["mode"] in ["reading_back", "awaiting_reply", "rejected"]
    ):
        auxiliary = d["speech"]
        d["mode"] = "reading_back"
        fresh(d)
        narrate(d)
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
    cmd = command(text, bare=purpose == "menu_reply")
    if cmd:
        a, arg = cmd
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
        raise Conflict("नंबर समझ नहीं आया। फिर चुनें।")
    return {
        "action": "replace" if purpose == "replacement" else "text",
        "text": text,
        "raw": text,
        "provenance": "recognition",
    }
