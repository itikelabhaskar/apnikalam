import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from context_eval import contains, evaluate
from correction_candidates import candidates


def example():
    return {
        "dataset_kind": "synthetic_contract_examples",
        "cases": [
            {
                "id": "one",
                "reference": "This is a page",
                "baseline": "This is a page",
                "contextual": "This is a Paige",
                "distractors": ["Paige"],
            }
        ],
    }


def test_context_insertions_are_separate_from_existing_baseline_errors():
    report = evaluate(example())
    assert report["distractors"]["false_flip_rate"] == 1
    manifest = example()
    manifest["cases"][0]["baseline"] = "This is a Paige"
    report = evaluate(manifest)
    assert report["distractors"]["false_flip_rate"] is None
    assert report["distractors"]["already_present_in_baseline"] == 1


def test_term_boundaries_scripts_and_exact_case_are_distinct():
    assert not contains("Mars", "Marshall")
    assert not contains("प्रकाश", "प्रकास")
    assert contains("DNA", "dna")
    assert not contains("DNA", "dna", exact=True)
    assert not contains("photosynthesis", "photo synthesis")
    assert contains("école", "e\u0301cole", exact=True)


def test_term_recall_and_paired_latency_summaries_use_the_declared_denominators():
    row = {
        "id": "first",
        "reference": "DNA और प्रकाश",
        "baseline": "dna और प्रकास",
        "contextual": "DNA और प्रकाश",
        "expected_terms": ["DNA", "प्रकाश"],
        "baseline_turn_ms": 10,
        "contextual_turn_ms": 20,
    }
    other = dict(row, id="second", baseline_turn_ms=5, contextual_turn_ms=15)
    report = evaluate(
        {"dataset_kind": "synthetic_contract_examples", "cases": [row, other]}
    )
    assert report["terms"]["labelled_term_entries"] == 4
    assert report["terms"]["baseline_recall"] == 0.5
    assert report["terms"]["contextual_recall"] == 1
    assert report["turn_latency"]["baseline"]["median_ms"] == 7.5
    assert report["turn_latency"]["contextual"]["p95_nearest_rank_ms"] == 20


@pytest.mark.parametrize("bad", [None, [], "manifest"])
def test_non_object_manifests_have_a_clear_type_error(bad):
    with pytest.raises(TypeError):
        evaluate(bad)


@pytest.mark.parametrize(
    "change",
    [
        {"expected_terms": ["absent"]},
        {"distractors": ["page"]},
        {"expected_terms": ["page", "PAGE"]},
        {"baseline_turn_ms": 1},
        {"baseline_turn_ms": -1, "contextual_turn_ms": 1},
        {"baseline_turn_ms": float("nan"), "contextual_turn_ms": 1},
        {"baseline_turn_ms": True, "contextual_turn_ms": 1},
    ],
)
def test_contradictory_labels_and_invalid_timing_are_refused(change):
    manifest = example()
    manifest["cases"][0].update(change)
    with pytest.raises(ValueError):
        evaluate(manifest)


def test_duplicates_are_refused_and_absent_measurements_stay_null():
    manifest = example()
    manifest["cases"].append(copy.deepcopy(manifest["cases"][0]))
    with pytest.raises(ValueError):
        evaluate(manifest)
    report = evaluate(example())
    assert report["turn_latency"]["baseline"]["median_ms"] is None
    assert report["terms"]["contextual_recall"] is None


def repair():
    return {
        "sample_id": "synthetic-one",
        "consent": True,
        "approved": True,
        "reason": "recognition_error",
        "audio_sha256": "a" * 64,
        "transcript": "I use photo synthesis today",
        "span": {"start": 6, "end": 21, "replacement": "photosynthesis"},
        "rewritten_document": "An unrelated rewritten answer",
    }


def test_only_the_annotated_recognition_span_is_used_and_identity_is_not_exported():
    row = repair()
    row["student_name"] = "Fictional private name"
    output = candidates([row])[0]
    assert output["candidate_reference"] == "I use photosynthesis today"
    assert output["requires_audio_review"] is True
    assert "student_name" not in output and "rewritten_document" not in output


@pytest.mark.parametrize(
    "change",
    [
        {"consent": False},
        {"consent": "true"},
        {"approved": False},
        {"reason": "learner_rewrite"},
    ],
)
def test_unconsented_unapproved_and_rewritten_answers_are_excluded(change):
    row = repair()
    row.update(change)
    assert candidates([row]) == []


def test_correction_offsets_and_duplicate_samples_are_refused():
    row = repair()
    row["span"]["start"] = -1
    with pytest.raises(ValueError):
        candidates([row])
    with pytest.raises(ValueError):
        candidates([repair(), repair()])
