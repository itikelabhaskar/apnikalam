"""Literal NFC strings; offsets are Python code points, never browser offsets."""

import json
import re
import unicodedata as u
from pathlib import Path

MENUS = json.loads(
    Path(__file__).with_name("menus.hi.json").read_text(encoding="utf-8")
)
PROMPTS = MENUS["prompts"]

EN_COMMANDS = {
    "read_question": ["read question", "question please"],
    "next_question": [
        "next question",
        "go to the next question",
        "go to next question",
        "move to the next question",
    ],
    "finish_answer": [
        "i'm done",
        "i am done",
        "that's my answer",
        "that is my answer",
        "done with this question",
        "finished my answer",
        "done",
        "finished",
        "that's it",
        "हो गया",
        "मेरा जवाब हो गया",
    ],
    "previous_question": ["previous question"],
    "choose_words": ["repair words", "choose words", "edit words"],
    "choose_sentence": ["choose sentence", "choose a sentence"],
    "glossary": ["word list", "teacher word list", "teacher's word list"],
    "spell": ["spell by letter", "spell word"],
    "inspect": ["inspect spelling", "read letters", "check spelling"],
    "delete": ["delete sentence"],
    "undo": ["undo", "undo last change"],
    "submit": [
        "review assignment",
        "review the assignment",
        "review my assignment",
        "review my answer",
        "review my answers",
        "review",
        "review my work",
        "रीव्यू असाइनमेंट",
        "रिव्यू असाइनमेंट",
        "असाइनमेंट रिव्यू करो",
    ],
    "send": [
        "send to teacher",
        "send a teacher",
        "send my answer",
        "send my answers",
        "send this copy",
        "submit now",
        "submit assignment",
        "send",
        "submit",
        "जमा करो",
        "जवाब भेजो",
        "टीचर को भेजो",
        "teacher ko bhejo",
        "jama karo",
    ],
    "repeat": ["read again", "repeat"],
    "help": ["help"],
    "cancel": ["cancel", "cancel change"],
    "back": ["go back", "back"],
    "page_next": ["next page"],
    "page_previous": ["previous page"],
    "spell_letters": ["hindi letters"],
    "spell_marks": ["vowel marks"],
    "spell_latin": ["english letters", "latin letters"],
    "spell_signs": ["numbers and symbols"],
    "spell_pop": ["remove last letter", "remove last piece"],
    "spell_done": ["use spelling", "done spelling"],
}


def normal(s):
    return u.normalize("NFC", s).strip()


def comparison(s):
    return normal(s).casefold().strip(' ,।.!?;:—-"“”')


def confirmation(s):
    s = comparison(s)
    if s in MENUS["yes"]:
        return True
    if s in MENUS["no"]:
        return False
    return None


HI_NUMBERS = (
    "शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उनासी अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सतासी अट्ठासी नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पंचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे"
).split()
ROMAN_NUMBERS = (
    "shunya ek do teen chaar paanch chhah saat aath nau das gyarah barah terah chaudah pandrah solah satrah atharah unnis bees ikkis bais teis chaubis pachchis chhabbis sattais atthais untis tees iktis battis taintis chauntis paintis chhattis saintis adtis untalis chalis iktalis bayalis taintalis chawalis paintalis chhiyalis saintalis adtalis unchas pachas ikyavan bavan tirpan chauvan pachpan chhappan sattavan atthavan unsath sath iksath basath tirsath chaunsath painsath chhiyasath sadsath adsath unhattar sattar ikhattar bahattar tihattar chauhattar pachhattar chhihattar satahattar athahattar unasi assi ikyasi bayasi tirasi chaurasi pachasi chhiyasi satasi atthasi navasi nabbe ikyanave banave tiranave chauranave pachanave chhiyanave sattanave atthanave ninyanave"
).split()


NUMBER_NAMES = {
    name: i for table in [HI_NUMBERS, ROMAN_NUMBERS] for i, name in enumerate(table)
}
NUMBER_NAMES.update({"पांच": 5, "छः": 6, "छह": 6, "panch": 5, "char": 4})
_EN_SMALL = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
NUMBER_NAMES.update({name: i for i, name in enumerate(_EN_SMALL)})
for _ten, _name in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split(), 2
):
    NUMBER_NAMES[_name] = _ten * 10
    for _unit in range(1, 10):
        NUMBER_NAMES[_name + " " + _EN_SMALL[_unit]] = _ten * 10 + _unit
        NUMBER_NAMES[_name + "-" + _EN_SMALL[_unit]] = _ten * 10 + _unit


def number(s):
    s = comparison(s)
    if s.isdecimal():
        n = int(s)
        return n if 0 <= n <= 999 else None
    if s in NUMBER_NAMES:
        return NUMBER_NAMES[s]
    match = re.fullmatch(r"(.*?)\s*(?:सौ|sau)\s*(.*)", s)
    if match:
        prefix, suffix = match.groups()
        first = (
            (int(prefix) if prefix.isdecimal() else NUMBER_NAMES.get(prefix))
            if prefix
            else 1
        )
        last = (
            (int(suffix) if suffix.isdecimal() else NUMBER_NAMES.get(suffix))
            if suffix
            else 0
        )
        if (
            first is not None
            and last is not None
            and 1 <= first <= 9
            and 0 <= last <= 99
        ):
            return first * 100 + last
    return None


WAKE = r"^(?:कलम|क़लम|kalam|column|calm|कॉलम)[\s,।:;.!?]+(.+)$"


def command_body(s):
    literal = normal(s).strip(' ,।;:—-"“”')
    m = re.match(WAKE, literal, re.I)
    return (m[1].strip(), True) if m else (literal, False)


def without_courtesy(s):
    s = re.sub(
        r"^(?:(?:can|could|would)\s+you[\s,]+)?(?:please[\s,]+)?", "", s, flags=re.I
    )
    s = re.sub(r"[,\s]+please[.!?।]*$", "", s, flags=re.I)
    return re.sub(r"^yes[,\s]+(?=send\b)", "", s, flags=re.I).strip()


def match_command(literal):
    s = " ".join(comparison(literal).replace("’", "'").split())
    for action, aliases in EN_COMMANDS.items():
        if s in aliases:
            return action, None
    english_question = re.fullmatch(r"question (.+)", s)
    if english_question and number(english_question[1]):
        return "question", number(english_question[1])
    english_replace = re.fullmatch(r"replace\s+(.+?)\s+with\s+(.+)", literal, re.I)
    if english_replace:
        return "one_replace", english_replace.groups()
    for item in MENUS["commands"]:
        if s in item["aliases"]:
            return (item["action"], None)
    m = re.fullmatch(r"(?:प्रश्न|prashn) (.+?)(?: पढ़ो| padho)?", s)
    if m and number(m[1]) is not None:
        return ("question", number(m[1]))
    m = re.fullmatch(
        r"(?:पिछले वाक्य में|pichhle vaakya mein) (.+?) (?:की जगह|ki jagah) (.+?) (?:लिखो|likho)[।.!?]*",
        literal,
        re.I,
    )
    if m:
        return ("one_replace", (m[1], m[2]))
    return None


def command(s, bare=False):
    literal, wake = command_body(s)
    if not bare and not wake:
        return None
    # Exact registered aliases take priority (notably "question please"). Strip
    # bounded politeness before dynamic arguments so it never enters a repair.
    compared = " ".join(comparison(literal).replace("’", "'").split())
    for action, aliases in EN_COMMANDS.items():
        if compared in aliases:
            return action, None
    for item in MENUS["commands"]:
        if compared in item["aliases"]:
            return item["action"], None
    return match_command(without_courtesy(literal))


def dictation_literal(s):
    m = re.fullmatch(
        r"(?:dictate|write literally|उत्तर लिखो|jawab likho)\s+(.+)", normal(s), re.I
    )
    return m[1] if m else None


def command_like(s):
    """Reserve command starters after a wake, not every sentence about Kalam."""
    body, wake = command_body(s)
    if not wake:
        return False
    head = comparison(without_courtesy(body)).split(maxsplit=1)[0:1]
    starters = {
        alias.split()[0] for aliases in EN_COMMANDS.values() for alias in aliases
    }
    starters.update(
        alias.split()[0] for item in MENUS["commands"] for alias in item["aliases"]
    )
    starters.update(["replace", "question", "prashn", "प्रश्न", "पिछले", "pichhle"])
    return bool(head and head[0] in starters)


def tokens(s):
    result = []
    for i, m in enumerate(re.finditer(r"\S+", s), 1):
        a, b = m.span()
        while a < b and u.category(s[a])[0] in "PS":
            a += 1
        while b > a and u.category(s[b - 1])[0] in "PS":
            b -= 1
        if a == b:
            a, b = m.span()
        result.append(
            {
                "id": str(i),
                "number": i,
                "start": a,
                "end": b,
                "literal": s[a:b],
                "token": m[0],
            }
        )
    return result


def replace_span(s, first, last, replacement):
    ts = tokens(s)
    if not 1 <= first <= last <= len(ts):
        raise ValueError("शब्द क्रम सीमा से बाहर है")
    return s[: ts[first - 1]["start"]] + normal(replacement) + s[ts[last - 1]["end"] :]


NAMES = {
    "्": "हलन्त विराम",
    "़": "नुक़्ता",
    "ं": "अनुस्वार",
    "ँ": "चन्द्रबिन्दु",
    "ः": "विसर्ग",
    " ": "खाली जगह",
    "\t": "टैब खाली जगह",
    "\n": "नई पंक्ति",
    "\u00a0": "NBSP अटूट खाली जगह",
    "\u200c": "ZWNJ असंयुक्त संकेत",
    "\u200d": "ZWJ संयुक्त संकेत",
    "ि": "छोटी इ की मात्रा",
    "ी": "बड़ी ई की मात्रा",
    "ा": "आ की मात्रा",
    "ु": "छोटी उ की मात्रा",
    "ू": "बड़ी ऊ की मात्रा",
    "े": "ए की मात्रा",
    "ै": "ऐ की मात्रा",
    "ो": "ओ की मात्रा",
    "ौ": "औ की मात्रा",
    "ृ": "ऋ की मात्रा",
    "ॅ": "ऍ की मात्रा",
    "ॉ": "ऑ की मात्रा",
    ".": "बिंदु",
    ",": "अल्प विराम",
    "।": "पूर्ण विराम",
    "!": "विस्मय चिन्ह",
    "?": "प्रश्न चिन्ह",
}
NAMES.update(
    {
        "ऱ": "देवनागरी र और नुक़्ता, एक कोड बिंदु 0931",
        "ऩ": "देवनागरी न और नुक़्ता, एक कोड बिंदु 0929",
        "ऴ": "देवनागरी ळ और नुक़्ता, एक कोड बिंदु 0934",
    }
)


def character_names(s, language="hi"):
    for c in s:
        if language in ["en", "hi-Latn"]:
            if c.isascii() and c.isalpha():
                yield ("Capital " if c.isupper() else "Lowercase ") + c.upper()
            elif c.isdecimal():
                yield (
                    "ASCII digit "
                    if c.isascii()
                    else "Devanagari digit "
                    if "०" <= c <= "९"
                    else u.name(c) + " digit "
                ) + str(int(c))
            elif c in {" ", ".", ",", "?", "!", "-", "'", "\n"}:
                yield {
                    " ": "space",
                    ".": "full stop",
                    ",": "comma",
                    "?": "question mark",
                    "!": "exclamation mark",
                    "-": "hyphen",
                    "'": "apostrophe",
                    "\n": "new line",
                }[c]
            else:
                yield u.name(c, "Unknown character") + " U+" + format(ord(c), "04X")
            continue
        if c in NAMES:
            name = NAMES[c]
        elif c.isascii() and c.isalpha():
            name = "अंग्रेज़ी " + ("बड़ा " if c.isupper() else "छोटा ") + c
        elif "\u0904" <= c <= "\u0939" and u.category(c).startswith("L"):
            name = "देवनागरी अक्षर " + c
        elif c.isdecimal() and (c.isascii() or "\u0966" <= c <= "\u096f"):
            name = ("अंग्रेज़ी अंक " if c.isascii() else "देवनागरी अंक ") + str(int(c))
        else:
            name = u.name(c, "अनजान") + " U+" + format(ord(c), "04X")
        yield name


def inspect_text(s, language="hi"):
    return " ; ".join(character_names(s, language))


def inspect_segments(s, limit=2000, language="hi"):
    segment = []
    length = 0
    for name in character_names(s, language):
        if segment and length + len(name) + 3 > limit:
            yield " ; ".join(segment)
            segment = []
            length = 0
        length += len(name) + (3 if segment else 0)
        segment.append(name)
    if segment:
        yield " ; ".join(segment)


LETTERS = list("अआइईउऊऋएऐओऔकखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहऑऍ")
MARKS = list("ािीुूृेैोौ़्ंँःॅॉ")
ALPHABETS = {
    "letters": LETTERS,
    "marks": MARKS,
    "latin": list("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"),
    "signs": list("0123456789")
    + [" ", ".", ",", "।", "?", "!", "-", "(", ")", ":", ";"],
}


def compose(pieces):
    s = "".join(pieces)
    # Validate each orthographic syllable, allowing a word-final virama.
    consonant = "[क-हक़-य़ऱऩऴ]"
    vowel = "[अ-औऄऑऍऎऒॠॡ]"
    syllable = rf"(?:{consonant}़?(?:्{consonant}़?)*(?:्|[ािीुूृॄेैोौॅॉॢॣ]?[ंँ]?ः?)|{vowel}[ंँ]?ः?)"
    pattern = rf"(?:{syllable}|[A-Za-z0-9\s.,।?!:;()\-])*"
    if not re.fullmatch(pattern, s):
        raise ValueError("यह मात्रा या चिन्ह यहाँ नहीं जुड़ सकता")
    return u.normalize("NFC", s)
