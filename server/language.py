"""Explicit guidance translations. Learner and teacher literals never enter this catalogue."""

import re
import unicodedata

LANGUAGES = {"en", "hi", "hi-Latn"}


def language(d):
    # Drafts created before language settings retain their original Hindi contract.
    return d.get("language", "hi")


def speech_language(d):
    return "en" if language(d) == "en" else "hi"


_CONSONANTS = dict(
    zip(
        "कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहक़ख़ग़ज़ड़ढ़फ़ऱ",
        [
            "k",
            "kh",
            "g",
            "gh",
            "ng",
            "ch",
            "chh",
            "j",
            "jh",
            "ny",
            "t",
            "th",
            "d",
            "dh",
            "n",
            "t",
            "th",
            "d",
            "dh",
            "n",
            "p",
            "ph",
            "b",
            "bh",
            "m",
            "y",
            "r",
            "l",
            "v",
            "sh",
            "sh",
            "s",
            "h",
            "q",
            "kh",
            "gh",
            "z",
            "r",
            "rh",
            "f",
            "r",
        ],
        strict=True,
    )
)
_VOWELS = dict(
    zip(
        "अआइईउऊऋएऐओऔऑऍ",
        ["a", "aa", "i", "ee", "u", "oo", "ri", "e", "ai", "o", "au", "o", "e"],
        strict=True,
    )
)
_MARKS = dict(
    zip(
        "ािीुूृेैोौॅॉ",
        ["aa", "i", "ee", "u", "oo", "ri", "e", "ai", "o", "au", "e", "o"],
        strict=True,
    )
)
_COMMON = {
    "क्या": "kya",
    "कहाँ": "kahan",
    "कहा": "kaha",
    "है": "hai",
    "हैं": "hain",
    "हाँ": "haan",
    "हां": "haan",
    "नहीं": "nahi",
    "मैं": "main",
    "में": "mein",
    "अपना": "apna",
    "अपने": "apne",
    "अपनी": "apni",
    "खाना": "khana",
    "पौधे": "paudhe",
    "बनाते": "banate",
    "और": "aur",
    "लिए": "liye",
    "यह": "yeh",
    "एक": "ek",
    "दो": "do",
    "तीन": "teen",
    "चार": "chaar",
    "पाँच": "paanch",
    "की": "ki",
    "भी": "bhi",
    "ही": "hi",
    "जी": "ji",
    "तो": "to",
    "था": "tha",
    "थी": "thi",
    "थे": "the",
    "करें": "karein",
    "हुआ": "hua",
    "हुई": "hui",
    "सही": "sahi",
    "माइक": "mic",
    "वाक्य": "vaakya",
    "प्रश्न": "prashn",
}


def _roman_word(word):
    if word in _COMMON:
        return _COMMON[word]
    parts = []
    i = 0
    while i < len(word):
        c = word[i]
        if c in _CONSONANTS:
            consonant = _CONSONANTS[c]
            if i + 1 < len(word) and word[i + 1] == "़":
                consonant = {"k": "q", "j": "z", "ph": "f", "d": "r"}.get(
                    consonant, consonant
                )
                i += 1
            if i + 1 < len(word) and word[i + 1] in _MARKS:
                parts.append(consonant + _MARKS[word[i + 1]])
                i += 1
            elif i + 1 < len(word) and word[i + 1] == "्":
                parts.append(consonant)
                i += 1
            else:
                parts.append(
                    consonant + ("a" if i < len(word) - 1 or len(word) == 1 else "")
                )
        elif c in _VOWELS:
            parts.append(_VOWELS[c])
        elif c in "ंँ":
            parts.append("n")
        elif c == "ः":
            parts.append("h")
        elif c == "।":
            parts.append(".")
        elif "०" <= c <= "९":
            parts.append(str(int(c)))
        elif c not in "़्":
            parts.append(c)
        i += 1
    return "".join(parts)


def romanize(text):
    """Deterministic, editable phonetic proposal, never a translation or spelling oracle."""
    return re.sub(
        r"[\u0900-\u097f]+",
        lambda m: _roman_word(unicodedata.normalize("NFC", m[0])),
        text,
    )


class Guide(str):
    def __new__(cls, text, spoken, lang):
        obj = str.__new__(cls, text)
        obj.spoken, obj.lang = spoken, lang
        return obj


# Keys are the established Hindi prompts; only explicitly marked guidance is translated.
ENGLISH = {
    "आदेश अलग से बोलिए। पहले कलम कहना वैकल्पिक है।": "Say a command on its own. Kalam is optional.",
    "प्रति तैयार है। इसे जाँचें, फिर तैयार होने पर पुष्टि करें।": "Your copy is ready. Check it, then confirm when ready.",
    "प्रस्तावित बदलाव जाँचें, फिर तय करें कि इसे रखना है या नहीं।": "Check the proposed change, then choose whether to keep it.",
    "तैयार होने पर अगला प्रश्न या समीक्षा करो कहें।": "Say next question or review assignment when you are ready.",
    "मसौदा बदल गया। अगला प्रश्न या समीक्षा करो कहें।": "Draft updated. Say next question or review assignment.",
    "आदेश समझ नहीं आया। अगला प्रश्न या समीक्षा करो कहें। आपका उत्तर नहीं बदला।": "I could not match that command. Say next question or review assignment. Your answer was not changed.",
    "शब्द क्रम सीमा से बाहर है": "Those word numbers are outside the available range. Choose again.",
    "क्या यह सही है?": "Is this sentence correct? Say yes or no.",
    "क्या यह वाक्य हटाना है?": "Remove this sentence? Say yes or no.",
    "क्या यह बदलाव वापस लेना है?": "Undo this change? Say yes or no.",
    "क्या यही उत्तर टीचर को भेजने हैं?": "Send this reviewed copy to your teacher? Say yes or no.",
    "पहले एक वाक्य लिखिए": "Write a sentence first.",
    "पहले लंबित बदलाव पूरा करें या रद्द करें": "Finish or cancel the pending change first.",
    "इस प्रश्न का उत्तर खाली है।": "This question has no answer yet.",
    "बदलाव वापस होगा": "The previous change will be undone.",
    "इस प्रश्न में 100 वाक्य पूरे हैं": "This question has reached its limit of 100 sentences.",
    "वाक्य हटाया गया।": "Sentence removed. Your other words are unchanged.",
    "बदलाव वापस लिया गया।": "Change undone.",
    "सुधार सहेजा गया।": "Correction saved. You can continue or review your assignment.",
    "वाक्य सहेजा गया।": "Sentence saved. Continue your answer, or say Kalam, review assignment.",
    "नया पाठ सुनें और फिर जवाब दें": "Read or listen to the current proposal before replying.",
    "नंबर बोलिए। आगे या पीछे से पन्ना बदलें।": "Say a number, or a range such as three to four. Say next page or previous page for more choices.",
    "पाठ चाहिए": "Enter some text.",
    "वाक्य 1 से 500 अक्षरों का होना चाहिए": "Use between 1 and 500 characters for a sentence.",
    "अब तक लिखे अक्षर।": "Letters so far.",
    "चुने हुए स्थान के लिए नया शब्द बोलिए। या कलम सूची, या कलम अक्षर से लिखो कहिए।": "Say the replacement. Or say Kalam, word list, or Kalam, spell by letter.",
    "अपना वाक्य फिर बोलिए।": "Say your sentence again. Nothing new has been saved.",
    "यह जवाब नहीं लिया गया। फिर प्रयास करें।": "That reply was not accepted. Please try again.",
    "आवाज़ समझ नहीं आई। फिर प्रयास करें।": "I could not recognise that recording. Please try again.",
    "पढ़ना फिर शुरू करें": "Restart the read-back before replying.",
    "समीक्षा की जमा क्रिया उपयोग करें": "Use the review and send action.",
    "सुधार नहीं सहेजा। चुने हुए स्थान के लिए नया शब्द बोलिए।": "Correction not saved. Say a new replacement for the selected words.",
    "फिर बोलिए या कलम शब्द चुनो कहिए। लंबित पाठ अभी सहेजा नहीं गया।": "Try the sentence again, or say Kalam, repair words. The proposal has not been saved.",
    "रद्द हुआ। उत्तर नहीं बदले।": "Cancelled. Your saved answers are unchanged.",
    "केवल हाँ या नहीं बोलिए।": "Please say just yes or no.",
    "जवाब समझ नहीं आया। माइक बंद है। फिर सुनें या जवाब नियंत्रण चुनें।": "I could not understand the reply. The microphone is off. Listen again or choose a reply button.",
    "पहले लंबित वाक्य का निर्णय करें": "Approve, repair or cancel the pending sentence first.",
    "नया शब्द बोलिए।": "Say a replacement word.",
    "लंबित बदलाव रद्द हुआ। सहेजा पाठ सुरक्षित है।": "Pending change cancelled. Your saved text is safe.",
    "पहले लंबित निर्णय पूरा करें": "Finish the pending decision first.",
    "पहले शब्द या शब्दों की सीमा चुनें": "Select a word or word range first.",
    "यह वाक्य इस प्रश्न का नहीं है": "That sentence belongs to another question.",
    "पहले शब्द सूची खोलें": "Open the word list first.",
    "नया शब्द बोलिए, या कलम सूची, या कलम अक्षर से लिखो कहिए।": "Say a replacement, or say Kalam, word list, or Kalam, spell by letter.",
    "शब्द फिर चुनें": "Select the words again.",
    "सूची में यह नंबर नहीं है": "That number is not in the list.",
    "पहले अक्षर से लिखो चुनें": "Choose spell by letter first.",
    "अक्षर नंबर सही नहीं है": "That letter number is not available.",
    "अक्षर खाली हैं": "No letters yet.",
    "वापस लेने के लिए कोई बदलाव नहीं है": "There is no saved change to undo.",
    "इस दिशा में प्रश्न नहीं है": "There are no more questions in that direction.",
    "कम से कम एक वाक्य सहेजें": "Approve at least one sentence first.",
    "पहले सूची खोलें": "Open a list first.",
    "इस दिशा में पन्ना नहीं है": "There are no more choices in that direction.",
    "हर आदेश से पहले कलम कहें।": "Start each command with Kalam. Your answer needs no wake word.",
    "विद्यार्थी और काम चुनने के लिए शुरुआत पर लौटें।": "Your writing workspace is already open.",
    "यह क्रिया उपलब्ध नहीं है": "That action is not available here.",
    "नंबर समझ नहीं आया। फिर चुनें।": "I could not understand the number. Choose again.",
    "पहले: {text}": "Before: {text}",
    "अब: {text}": "After: {text}",
    "चुना हुआ पाठ: {text}": "Selected words: {text}",
    "{first} से {last}: {text}": "Words {first} to {last}: {text}",
    "अंदर बदलने वाली जगह और चिन्ह: {text}": "Spaces and punctuation inside the selection: {text}",
    "काम फिर खुला।": "Your work is ready. Continue writing or review your assignment.",
    "टीचर को भेज दिया। रसीद {receipt}": "Sent to your teacher. Receipt {receipt}.",
    "भाषा बदल गई। सहेजे शब्द नहीं बदले।": "Language changed. Your saved words have not changed.",
    "लंबित पाठ या रिकॉर्डिंग के दौरान भाषा नहीं बदल सकती": "Finish or cancel the pending proposal or recording before changing language.",
}


def guide(d, template, **values):
    lang = language(d)
    reverse = {value: key for key, value in ENGLISH.items()}
    template = reverse.get(str(template), template)
    source = ENGLISH.get(template, template) if lang == "en" else template
    spoken = source.format(**values) if values else source
    # Only guide text is romanised here; literal values must retain their case/characters.
    if lang == "hi-Latn":
        display = romanize(source).format(**values) if values else romanize(source)
    else:
        display = spoken
    spoken_language = (
        "en"
        if lang == "en"
        or (
            re.search(r"[A-Za-z]", source) and not re.search(r"[\u0900-\u097f]", source)
        )
        else "hi"
    )
    return Guide(display, spoken, spoken_language)


def content_language(text, d):
    if re.search(r"[\u0900-\u097f]", text):
        return "hi"
    return "en" if re.search(r"[A-Za-z]", text) else speech_language(d)


def recognised_text(d, text):
    return romanize(text) if language(d) == "hi-Latn" else text
