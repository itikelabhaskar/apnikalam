"""CPU-only paired transcript evaluation; never calls or trains a speech model."""

import argparse
import hashlib
import json
import math
import statistics
import unicodedata
from pathlib import Path

from metrics import normalise, score


def text(value, field, allow_empty=False):
    if not isinstance(value, str) or len(value) > 3000:
        raise ValueError(f"{field} must be text of at most 3000 characters")
    if not allow_empty and not value.strip():
        raise ValueError(f"{field} must not be empty")
    return value


def contains(term, passage, exact=False):
    def tokens(value):
        if exact:
            return unicodedata.normalize("NFC", value).split()
        return normalise(value).split()

    needle, haystack = tokens(term), tokens(passage)
    return bool(needle) and any(
        haystack[i : i + len(needle)] == needle
        for i in range(len(haystack) - len(needle) + 1)
    )


def labels(row, field):
    values = row.get(field, [])
    if not isinstance(values, list):
        raise TypeError(f"{field} must be a list")
    seen = set()
    for value in values:
        key = normalise(text(value, field))
        if not key or key in seen:
            raise ValueError(f"{field} contains an empty or duplicate term")
        seen.add(key)
    return values


def timing(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("Turn latency must be a finite, non-negative number")
    return value


def latency_summary(values):
    if not values:
        return {"samples": 0, "median_ms": None, "p95_nearest_rank_ms": None}
    values = sorted(values)
    return {
        "samples": len(values),
        "median_ms": statistics.median(values),
        "p95_nearest_rank_ms": values[math.ceil(0.95 * len(values)) - 1],
    }


def evaluate(manifest):
    if not isinstance(manifest, dict):
        raise TypeError("Manifest must be an object")
    kind = manifest.get("dataset_kind")
    if kind not in {"synthetic_contract_examples", "public_audio", "consented_field"}:
        raise ValueError("Declare the dataset_kind explicitly")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not 1 <= len(cases) <= 1000:
        raise ValueError("Provide 1 to 1000 paired cases")
    seen = set()
    expected = baseline_hits = context_hits = exact_hits = 0
    at_risk = flips = baseline_distractors = 0
    baseline_rows, context_rows, baseline_times, context_times = [], [], [], []
    for row in cases:
        if not isinstance(row, dict):
            raise TypeError("Each paired case must be an object")
        case_id = text(row.get("id"), "id")
        if case_id in seen:
            raise ValueError("Duplicate case id")
        seen.add(case_id)
        reference = text(row.get("reference"), "reference")
        if not normalise(reference):
            raise ValueError("Reference needs scorable words")
        baseline = text(row.get("baseline"), "baseline", allow_empty=True)
        contextual = text(row.get("contextual"), "contextual", allow_empty=True)
        for term in labels(row, "expected_terms"):
            if not contains(term, reference):
                raise ValueError("Expected term is absent from its reference")
            expected += 1
            baseline_hits += contains(term, baseline)
            context_hits += contains(term, contextual)
            exact_hits += contains(term, contextual, exact=True)
        for term in labels(row, "distractors"):
            if contains(term, reference):
                raise ValueError("Distractor is actually present in the reference")
            if contains(term, baseline):
                baseline_distractors += 1
            else:
                at_risk += 1
                flips += contains(term, contextual)
        baseline_rows.append({"reference": reference, "hypothesis": baseline})
        context_rows.append({"reference": reference, "hypothesis": contextual})
        pair = [name in row for name in ("baseline_turn_ms", "contextual_turn_ms")]
        if any(pair) and not all(pair):
            raise ValueError("Turn timings must be paired for the same recording")
        if all(pair):
            baseline_times.append(timing(row["baseline_turn_ms"]))
            context_times.append(timing(row["contextual_turn_ms"]))
    return {
        "dataset_kind": kind,
        "cases": len(cases),
        "baseline": score(baseline_rows),
        "contextual": score(context_rows),
        "terms": {
            "labelled_term_entries": expected,
            "baseline_recall": baseline_hits / expected if expected else None,
            "contextual_recall": context_hits / expected if expected else None,
            "contextual_case_sensitive_whitespace_token_recall": exact_hits / expected
            if expected
            else None,
        },
        "distractors": {
            "eligible_absent_from_gold_and_baseline": at_risk,
            "new_context_insertions": flips,
            "false_flip_rate": flips / at_risk if at_risk else None,
            "already_present_in_baseline": baseline_distractors,
        },
        "turn_latency": {
            "contract": "Caller-supplied speech-end to read-back-start milliseconds",
            "baseline": latency_summary(baseline_times),
            "contextual": latency_summary(context_times),
        },
        "interpretation": "Transcript scoring only. Synthetic fixtures are not model or learner results. Timings are supplied, not measured by this tool.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    raw = args.input.read_bytes()
    try:
        report = evaluate(json.loads(raw.decode("utf-8-sig")))
    except (ValueError, TypeError, AttributeError) as error:
        parser.error(str(error))
    report["input_sha256"] = hashlib.sha256(raw).hexdigest()
    encoded = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(encoded, encoding="utf-8")
    else:
        print(encoded, end="")


if __name__ == "__main__":
    main()
