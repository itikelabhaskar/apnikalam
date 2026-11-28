import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from metrics import distance, normalise, score
from prepare import group_split, text_key
from select_export import needs_second
from phone_benchmark import audio_context, parse_resources, selection
from compare import compare


class Contracts(unittest.TestCase):
    def test_scoring_counts_insertions_and_never_hides_script_changes(self):
        self.assertEqual(distance("a b".split(), "a b c d".split()), 2)
        self.assertEqual(distance([], ["noise", "words"]), 2)
        result = score([{"reference": "one", "hypothesis": "one two three"}])
        self.assertEqual(result["wer"], 2)
        self.assertNotEqual(normalise("हंस"), normalise("हँस"))
        self.assertNotEqual(normalise("कलम"), normalise("क़लम"))
        self.assertNotEqual(normalise("DNA"), normalise("डीएनए"))
        self.assertEqual(normalise("École"), normalise("école"))

    def test_casefold_score_is_separate_from_exact_latin_sequence(self):
        result = score([{"reference": "DNA ठीक है", "hypothesis": "dna ठीक है"}])
        self.assertEqual(result["wer"], 0)
        self.assertEqual(result["latin_sequence_exact_clips"], 0)
        self.assertEqual(result["latin_reference_clips"], 1)

    def test_empty_reference_is_not_a_fake_zero_error_score(self):
        result = score([{"reference": "", "hypothesis": "invented"}])
        self.assertIsNone(result["wer"])
        self.assertEqual(result["word_edits"], 1)

    def test_source_groups_cannot_change_partition_between_segments(self):
        assignments = {group: group_split(group, 127) for group in map(str, range(100))}
        self.assertEqual(set(assignments.values()), {"train", "dev", "test"})
        for group, split in assignments.items():
            self.assertEqual(group_split(group, 127), split)
        self.assertEqual(text_key(" DNA  ठीक "), text_key("dna ठीक"))

    def test_selection_uses_dev_only_and_requests_second_when_no_gain(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            directory = root / "results/attempt1"
            directory.mkdir(parents=True)
            summary = {"best_dev_wer": 0.4, "baseline_dev_wer": 0.5}
            (directory / "summary.json").write_text(json.dumps(summary))
            self.assertFalse(needs_second(root))
            summary["best_dev_wer"] = 0.51
            (directory / "summary.json").write_text(json.dumps(summary))
            self.assertTrue(needs_second(root))

    def test_run_config_pins_sources_and_four_gpu_world(self):
        config = json.loads(
            (Path(__file__).resolve().parents[1] / "run-config.json").read_text()
        )
        self.assertEqual(config["training"]["gpus"], 4)
        self.assertEqual(config["phone_target"]["model"], "Google Pixel 7 Pro")
        self.assertFalse(config["training"]["test_used_for_selection"])
        self.assertEqual(len(config["dataset"]["revision"]), 40)
        for source in config["models"].values():
            self.assertEqual(len(source["revision"]), 40)

    def test_phone_selection_never_mixes_training_into_test(self):
        rows = [
            {"id": str(i), "split": "train" if i < 10 else "test"} for i in range(30)
        ]
        selected = selection(rows, "test", 8)
        self.assertEqual(selected, selection(list(reversed(rows)), "test", 8))
        self.assertTrue(all(row["split"] == "test" for row in selected))
        with self.assertRaises(ValueError):
            selection(rows, "test", 21)
        with self.assertRaises(ValueError):
            selection(rows, "test", 0)

    def test_phone_resources_are_measured_and_audio_context_covers_whole_clip(self):
        parsed = parse_resources(
            "Real time (s): 13.05\nMax RSS (KiB): 462056\nwhisper_print_timings: total time = 12963.03 ms\n"
        )
        self.assertEqual(parsed["peak_rss_bytes"], 462056 * 1024)
        self.assertAlmostEqual(parsed["native_total_seconds"], 12.96303)
        self.assertNotIn("model_load_seconds", parsed)
        self.assertEqual(audio_context(5, "full"), 0)
        for duration in [2, 5, 12.775, 20]:
            self.assertGreaterEqual(audio_context(duration, "adaptive"), duration * 50)

    def test_paired_comparison_refuses_changed_audio_and_duplicate_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            row = {
                "id": "a",
                "pcm_sha256": "one",
                "speaker_group": "g",
                "reference": "one",
                "hypothesis": "one",
            }
            for name in ["base", "new"]:
                (root / (name + ".json")).write_text(
                    json.dumps({**score([row]), "model_directory_bytes": 100})
                )
                (root / (name + ".jsonl")).write_text(json.dumps(row) + "\n")
            row["pcm_sha256"] = "changed"
            (root / "new.jsonl").write_text(json.dumps(row) + "\n")
            with self.assertRaises(AssertionError):
                compare(root / "base.json", root / "new.json")
            (root / "base.jsonl").write_text((json.dumps(row) + "\n") * 2)
            with self.assertRaises(AssertionError):
                compare(root / "base.json", root / "new.json")

    def test_paired_comparison_recomputes_the_reported_aggregate(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            base = {
                "id": "a",
                "pcm_sha256": "one",
                "speaker_group": "g",
                "reference": "one",
                "hypothesis": "wrong",
            }
            new = {**base, "hypothesis": "one"}
            for name, row in [("base", base), ("new", new)]:
                (root / (name + ".json")).write_text(
                    json.dumps({**score([row]), "model_directory_bytes": 100})
                )
                (root / (name + ".jsonl")).write_text(
                    json.dumps(row) + "\n", encoding="utf-8"
                )
            result = compare(root / "base.json", root / "new.json")
            self.assertEqual(result["wer_improvement_percentage_points"], 100)
            wrong = {**score([new]), "wer": 0.25, "model_directory_bytes": 100}
            (root / "new.json").write_text(json.dumps(wrong))
            with self.assertRaises(AssertionError):
                compare(root / "base.json", root / "new.json")


if __name__ == "__main__":
    unittest.main()
