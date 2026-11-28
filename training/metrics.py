"""Frozen, script-preserving scoring shared by model and deployment evaluation."""

import re
import unicodedata


def normalise(text):
    text = unicodedata.normalize("NFC", text)
    text = "".join(
        char.casefold() if "LATIN" in unicodedata.name(char, "") else char
        for char in text
    )
    text = "".join(
        " " if unicodedata.category(char)[0] in "PS" else char for char in text
    )
    return " ".join(text.split())


def distance(left, right):
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            current.append(
                min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (a != b))
            )
        previous = current
    return previous[-1]


def score(rows):
    word_edits = char_edits = word_count = char_count = latin_cases = latin_exact = 0
    for row in rows:
        reference, hypothesis = (
            normalise(row["reference"]),
            normalise(row["hypothesis"]),
        )
        word_count += len(reference.split())
        char_count += len(reference)
        word_edits += distance(reference.split(), hypothesis.split())
        char_edits += distance(reference, hypothesis)
        latin = re.findall(r"[A-Za-z]+", row["reference"])
        if latin:
            latin_cases += 1
            latin_exact += latin == re.findall(r"[A-Za-z]+", row["hypothesis"])
    return {
        "clips": len(rows),
        "word_edits": word_edits,
        "reference_words": word_count,
        "wer": word_edits / word_count if word_count else None,
        "char_edits": char_edits,
        "reference_chars_including_spaces": char_count,
        "cer": char_edits / char_count if char_count else None,
        "latin_sequence_exact_clips": latin_exact,
        "latin_reference_clips": latin_cases,
        "approval_or_classroom_task_evidence": "not exercised by this public ASR corpus",
    }
