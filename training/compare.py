"""Paired, source-group resampling. These intervals do not establish pupil generalisation."""

import argparse
import json
import random
from pathlib import Path

from metrics import distance, normalise, score


def compare(baseline_path, candidate_path):
    baseline = json.loads(baseline_path.read_text())
    candidate = json.loads(candidate_path.read_text())

    def rows(path):
        values = [
            json.loads(line)
            for line in path.with_suffix(".jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        indexed = {r["id"]: r for r in values}
        assert len(indexed) == len(values), "Duplicate example IDs in result file"
        assert values, "Empty comparison is not accuracy evidence"
        return indexed

    before, after = rows(baseline_path), rows(candidate_path)
    assert before.keys() == after.keys(), "Cannot compare different example selections"
    for reported, actual_rows in [(baseline, before), (candidate, after)]:
        actual = score(list(actual_rows.values()))
        for field in ["clips", "word_edits", "reference_words", "wer"]:
            assert reported[field] == actual[field], (
                "Reported aggregate disagrees with literal predictions: " + field
            )
    groups = {}
    for ident, row in before.items():
        new = after[ident]
        assert (
            row["pcm_sha256"] == new["pcm_sha256"]
            and row["reference"] == new["reference"]
        )
        assert row["speaker_group"] == new["speaker_group"], "Resampling groups changed"
        reference = normalise(row["reference"]).split()
        item = groups.setdefault(row["speaker_group"], [0, 0, 0])
        item[0] += distance(reference, normalise(row["hypothesis"]).split())
        item[1] += distance(reference, normalise(new["hypothesis"]).split())
        item[2] += len(reference)
    rng = random.Random(127)
    values = list(groups.values())
    draws = []
    for _ in range(2000):
        selected = [rng.choice(values) for _ in values]
        words = sum(v[2] for v in selected)
        draws.append(
            (sum(v[0] for v in selected) - sum(v[1] for v in selected)) / words
        )
    draws.sort()
    return {
        "baseline": baseline,
        "candidate": candidate,
        "paired_examples": len(before),
        "resampling_groups": len(groups),
        "resampling_unit": "Source ID surrogate, not verified human identity",
        "wer_improvement_percentage_points": 100 * (baseline["wer"] - candidate["wer"]),
        "relative_wer_reduction": (baseline["wer"] - candidate["wer"]) / baseline["wer"]
        if baseline["wer"]
        else None,
        "group_bootstrap_95_interval_percentage_points": [
            100 * draws[50],
            100 * draws[1949],
        ],
        "artifact_size_ratio": baseline["model_directory_bytes"]
        / candidate["model_directory_bytes"],
        "scope": "Public technical Hindi-English adaptation holdout; pretraining exposure and real product utility unverified",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.baseline, args.candidate)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {k: v for k, v in result.items() if k not in ("baseline", "candidate")}
        ),
        flush=True,
    )
