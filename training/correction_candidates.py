"""Prepare explicitly consented recognition repairs for later audio review."""

import argparse
import json
import re
from pathlib import Path


def candidates(records):
    if not isinstance(records, list):
        raise TypeError("Input must be a list")
    result, seen = [], set()
    for row in records:
        if not isinstance(row, dict):
            raise TypeError("Each correction must be an object")
        if not (
            row.get("consent") is True
            and row.get("approved") is True
            and row.get("reason") == "recognition_error"
        ):
            continue
        sample = row.get("sample_id")
        original = row.get("transcript")
        digest = row.get("audio_sha256", "")
        span = row.get("span", {})
        if not isinstance(span, dict):
            raise TypeError("Correction span must be an object")
        start, end, replacement = (
            span.get("start"),
            span.get("end"),
            span.get("replacement"),
        )
        if (
            not isinstance(sample, str)
            or not sample.strip()
            or sample in seen
            or not isinstance(original, str)
            or not 1 <= len(original) <= 3000
            or not isinstance(digest, str)
            or not re.fullmatch(r"[a-f0-9]{64}", digest)
            or type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= len(original)
            or not isinstance(replacement, str)
            or not replacement.strip()
            or len(replacement) > 3000
        ):
            raise ValueError("Invalid or duplicate consented correction candidate")
        seen.add(sample)
        reference = original[:start] + replacement + original[end:]
        result.append(
            {
                "sample_id": sample,
                "audio_sha256": digest,
                "candidate_reference": reference,
                "requires_audio_review": True,
            }
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "input", type=Path, help="JSON list of explicitly annotated repairs"
    )
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        records = json.loads(args.input.read_text(encoding="utf-8-sig"))
        if not isinstance(records, list):
            raise TypeError("Input must be a list")
        result = candidates(records)
    except (ValueError, TypeError, AttributeError) as error:
        parser.error(str(error))
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"Prepared {len(result)} candidates for audio review; no training or upload performed."
    )


if __name__ == "__main__":
    main()
