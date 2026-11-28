"""CPU preparation inside a Slurm allocation. No credentials or synthetic evaluation audio."""

import argparse
import concurrent.futures
import hashlib
import io
import json
import math
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def status(root, phase, **fields):
    value = {"phase": phase, "at": time.time(), **fields}
    temp = root / "status.next"
    temp.write_text(json.dumps(value, ensure_ascii=True), encoding="utf-8")
    temp.replace(root / "status.json")
    print(json.dumps(value), flush=True)


def request(url, binary=False):
    for attempt in range(4):
        try:
            with urlopen(
                Request(url, headers={"User-Agent": "Voice-adaptation research/1"}),
                timeout=60,
            ) as response:
                data = response.read(3_000_001)
            if len(data) > 3_000_000:
                raise ValueError("Response exceeds the per-clip or metadata size bound")
            return data if binary else json.loads(data)
        except Exception as error:
            if attempt == 3:
                # Do not put expiring/signed download URLs into logs.
                raise RuntimeError(
                    "Public source request failed: " + type(error).__name__
                ) from None
            time.sleep(min(15, 2**attempt))


def group_split(group, seed):
    number = int(hashlib.sha256(f"{seed}:{group}".encode()).hexdigest()[:8], 16) / 2**32
    return "train" if number < 0.7 else "dev" if number < 0.85 else "test"


def text_key(text):
    return " ".join(unicodedata.normalize("NFC", text).split()).casefold()


def prepare(root):
    import numpy as np
    import soundfile as sf
    import torch
    from huggingface_hub import snapshot_download
    from transformers import WhisperProcessor

    torch.set_num_threads(4)
    config = json.loads((root / "source/run-config.json").read_text())
    dataset = config["dataset"]
    api = "https://huggingface.co/api/datasets/" + dataset["repo"]
    if request(api)["sha"] != dataset["revision"]:
        raise ValueError("Dataset revision changed before selection")
    models = root / "models"
    for name, model in config["models"].items():
        status(root, "model_download", model=name)
        snapshot_download(
            model["repo"],
            revision=model["revision"],
            local_dir=str(models / name),
            allow_patterns=["*.safetensors", "*.json", "*.txt", "README.md"],
            token=False,
            max_workers=4,
        )
    processor = WhisperProcessor.from_pretrained(
        models / "hindi-small", language="hi", task="transcribe"
    )
    selection = dataset["metadata_offsets"]
    offsets = list(range(selection["start"], selection["stop"], selection["step"]))

    def page(offset):
        query = urlencode(
            {
                "dataset": dataset["repo"],
                "config": dataset["config"],
                "split": dataset["split"],
                "offset": offset,
                "length": selection["length"],
            }
        )
        return [
            entry["row"]
            for entry in request(
                "https://datasets-server.huggingface.co/rows?" + query
            )["rows"]
        ]

    status(root, "metadata", pages=len(offsets))
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        rows = [row for batch in pool.map(page, offsets) for row in batch]
    seen = set()
    by_split = {name: [] for name in ("train", "dev", "test")}
    for row in rows:
        ident = row["segment_id"]
        text = row["transcript"]
        speaker = str(row["speaker_id"])
        if ident in seen or not isinstance(text, str) or not text.strip():
            continue
        seen.add(ident)
        split = group_split(speaker, config["seed"])
        by_split[split].append(row)
    for rows in by_split.values():
        rows.sort(
            key=lambda row: hashlib.sha256(
                (str(config["seed"]) + row["segment_id"]).encode()
            ).hexdigest()
        )
    status(
        root, "audio_and_features", candidates={k: len(v) for k, v in by_split.items()}
    )
    audio_dir, features_dir = root / "data/audio", root / "data/features"
    audio_dir.mkdir(parents=True, exist_ok=True)
    features_dir.mkdir(parents=True, exist_ok=True)
    failures = []
    records = []

    def audio(row):
        try:
            raw = request(row["audio"][0]["src"], binary=True)
            samples, rate = sf.read(io.BytesIO(raw), dtype="float32", always_2d=True)
            samples = samples.mean(axis=1)
            if rate != 16000:
                from scipy.signal import resample_poly

                divisor = math.gcd(rate, 16000)
                samples = resample_poly(
                    samples, 16000 // divisor, rate // divisor
                ).astype(np.float32)
            duration = len(samples) / 16000
            if not dataset["min_seconds"] <= duration <= dataset["max_seconds"]:
                return row, None, "duration"
            return row, (raw, samples, duration), None
        except Exception as error:
            return row, None, type(error).__name__

    for split in ("dev", "test", "train"):
        limit = dataset[split + "_max_clips"]
        seconds = 0
        count = 0
        for start in range(0, len(by_split[split]), 16):
            if (
                count >= limit
                or split == "train"
                and seconds >= dataset["train_max_hours"] * 3600
            ):
                break
            batch = by_split[split][start : start + 16]
            with concurrent.futures.ThreadPoolExecutor(6) as pool:
                for row, result, failure in pool.map(audio, batch):
                    if failure:
                        failures.append({"id": row["segment_id"], "reason": failure})
                        continue
                    if count >= limit:
                        continue
                    raw, samples, duration = result
                    ident = row["segment_id"]
                    filename = hashlib.sha256(ident.encode()).hexdigest()[:24]
                    pcm = np.rint(np.clip(samples, -1, 1 - 1 / 32768) * 32768).astype(
                        "<i2"
                    )
                    sf.write(
                        audio_dir / (filename + ".wav"), pcm, 16000, subtype="PCM_16"
                    )
                    canonical = pcm.astype(np.float32) / 32768
                    features = processor.feature_extractor(
                        canonical, sampling_rate=16000
                    ).input_features[0]
                    np.save(
                        features_dir / (filename + ".npy"),
                        features.astype(np.float16),
                        allow_pickle=False,
                    )
                    records.append(
                        {
                            "id": ident,
                            "dataset": dataset["repo"],
                            "revision": dataset["revision"],
                            "source_split": dataset["split"],
                            "split": split,
                            "speaker_group": str(row["speaker_id"]),
                            "recording_group": ident.rsplit("_", 1)[0],
                            "text": row["transcript"],
                            "seconds": duration,
                            "source_audio_sha256": hashlib.sha256(raw).hexdigest(),
                            "pcm_sha256": hashlib.sha256(pcm.tobytes()).hexdigest(),
                            "audio": f"data/audio/{filename}.wav",
                            "features": f"data/features/{filename}.npy",
                            "origin": "public_human_recording",
                            "license": dataset["original_license"],
                        }
                    )
                    count += 1
                    seconds += duration
            status(
                root,
                "audio_and_features",
                split=split,
                clips=count,
                hours=round(seconds / 3600, 3),
                failures=len(failures),
            )
    # Test takes priority over dev, and evaluation takes priority over train. Never delete raw files.
    retained = []
    audio_seen, text_seen = set(), set()
    for split in ("test", "dev", "train"):
        for row in (r for r in records if r["split"] == split):
            key = text_key(row["text"])
            if row["pcm_sha256"] in audio_seen or key in text_seen:
                failures.append(
                    {"id": row["id"], "reason": "duplicate_audio_or_text_excluded"}
                )
                continue
            retained.append(row)
            audio_seen.add(row["pcm_sha256"])
            text_seen.add(key)
    for field in ("speaker_group", "recording_group"):
        groups = {
            split: {r[field] for r in retained if r["split"] == split}
            for split in by_split
        }
        assert not (
            groups["train"] & groups["dev"]
            or groups["train"] & groups["test"]
            or groups["dev"] & groups["test"]
        )
    if request(api)["sha"] != dataset["revision"]:
        raise ValueError("Dataset changed during preparation; no training allowed")
    counts = {split: sum(r["split"] == split for r in retained) for split in by_split}
    if counts["train"] < 128 or counts["dev"] < 16 or counts["test"] < 32:
        raise ValueError(
            "Insufficient retained clips after split/duplicate checks: " + str(counts)
        )
    manifest = root / "data/manifest.jsonl"
    manifest.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in retained),
        encoding="utf-8",
    )
    stats = {
        "counts": counts,
        "hours": {
            s: sum(r["seconds"] for r in retained if r["split"] == s) / 3600
            for s in by_split
        },
        "source_groups": {
            s: len({r["speaker_group"] for r in retained if r["split"] == s})
            for s in by_split
        },
        "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
        "exclusions": failures,
        "public_pretrained_exposure": "unknown; not a fresh product/phone trial",
        "synthetic_audio": False,
    }
    (root / "data/stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    (root / "data/ATTRIBUTION.txt").write_text(
        "MUCS2021 Hindi-English, original https://openslr.org/104, CC-BY-SA-4.0.\n"
        "Mirror dianavdavidson/MUCS-Hinglish at "
        + dataset["revision"]
        + ". Original terms retained.\n"
        "Model Collabora Hindi Small: CC-BY-4.0, attribution to Collabora. No redistribution decision yet.\n"
    )
    status(root, "prepared", counts=counts, manifest_sha256=stats["manifest_sha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    prepare(parser.parse_args().root)
