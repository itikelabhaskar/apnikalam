"""Select on dev only, then merge and export. This never changes the running app."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path


def summaries(root):
    return [
        json.loads(p.read_text())
        for p in sorted((root / "results").glob("attempt*/summary.json"))
    ]


def needs_second(root):
    values = summaries(root)
    return (
        not values
        or min(v["best_dev_wer"] for v in values) >= values[0]["baseline_dev_wer"]
    )


def export(root):
    import torch
    import ctranslate2
    from peft import PeftModel
    from transformers import WhisperForConditionalGeneration, WhisperProcessor

    torch.set_num_threads(4)
    values = summaries(root)
    if not values:
        raise ValueError("No completed validation/checkpoint to select")
    chosen = min(values, key=lambda v: v["best_dev_wer"])
    config = json.loads((root / "source/run-config.json").read_text())
    source = config["models"][config["training"]["base"]]
    original = root / "models" / config["training"]["base"]
    base = WhisperForConditionalGeneration.from_pretrained(
        original, torch_dtype=torch.float32, use_safetensors=True, local_files_only=True
    )
    checkpoint = Path(chosen["best_checkpoint"])
    assert checkpoint.is_relative_to(root / "results")
    model = PeftModel.from_pretrained(base, checkpoint).merge_and_unload()
    model.config._name_or_path = source["repo"]
    model.config.use_cache = True
    model.generation_config.forced_decoder_ids = None
    # Keep any earlier failed export intact; never prune an old artifact on Ada.
    merged = root / "results/merged-release01"
    model.save_pretrained(merged, safe_serialization=True)
    WhisperProcessor.from_pretrained(
        original, language="hi", task="transcribe"
    ).save_pretrained(merged)
    # The pinned processor saves a slow tokenizer (vocab/merges), while CT2 needs its JSON form.
    # LoRA never changes the vocabulary: retain the original exact fast-tokenizer asset.
    for filename in ("vocab.json", "added_tokens.json"):
        if (merged / filename).exists():
            assert json.loads((merged / filename).read_text()) == json.loads(
                (original / filename).read_text()
            )
    shutil.copyfile(original / "tokenizer.json", merged / "tokenizer.json")
    target = root / "results/ct2-int8-release01"

    class CompatibleConverter(ctranslate2.converters.TransformersConverter):
        def load_model(self, model_class, model_name_or_path, **kwargs):
            # CT2 4.9 renamed this keyword for Transformers5; training is pinned to4.46.
            if "dtype" in kwargs:
                kwargs["torch_dtype"] = kwargs.pop("dtype")
            return model_class.from_pretrained(model_name_or_path, **kwargs)

    converter = CompatibleConverter(
        str(merged), copy_files=["tokenizer.json", "preprocessor_config.json"]
    )
    converter.convert(str(target), quantization="int8")
    hashes = {}
    for path in target.rglob("*"):
        if path.is_file():
            digest = hashlib.sha256()
            with path.open("rb") as file:
                for chunk in iter(lambda: file.read(8 * 1024 * 1024), b""):
                    digest.update(chunk)
            hashes[str(path.relative_to(target))] = {
                "bytes": path.stat().st_size,
                "sha256": digest.hexdigest(),
            }
    selection = {
        "selected": chosen,
        "attempts": values,
        "selection_split": "dev",
        "test_consulted": False,
        "merged_directory": merged.name,
        "deployment_directory": target.name,
        "improved_dev": chosen["best_dev_wer"] < chosen["baseline_dev_wer"],
        "artifact": hashes,
        "base": source,
        "auto_app_promotion": False,
        "phone_verified": False,
    }
    (root / "results/selection.json").write_text(json.dumps(selection, indent=2))
    print(json.dumps(selection), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--needs-second", action="store_true")
    args = parser.parse_args()
    if args.needs_second:
        raise SystemExit(0 if needs_second(args.root) else 1)
    export(args.root)
