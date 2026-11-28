"""Re-score the exact deployment artifact on frozen audio, with the same CPU contract."""

import argparse
import hashlib
import json
import statistics
import time
import wave
from pathlib import Path

from metrics import score


def select_evaluation(rows, split, latency_only=False):
    dev = [row for row in rows if row["split"] == "dev"]
    selected = (
        dev[5:29] if latency_only else [row for row in rows if row["split"] == split]
    )
    if split not in ("dev", "test") or not selected:
        raise ValueError("Only a nonempty dev/test selection can be evaluated")
    return selected, dev[:5]


def file_hash(path):
    value = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(8 * 1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def main(args):
    import resource
    import numpy as np
    import ctranslate2
    import faster_whisper
    from faster_whisper import WhisperModel

    root = args.study.resolve()
    rows = [
        json.loads(line)
        for line in (root / "data/manifest.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    test, dev = select_evaluation(rows, args.split, args.latency_only)

    def audio(row):
        path = (root / row["audio"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Audio escapes frozen study root")
        with wave.open(str(path)) as source:
            assert (
                source.getnchannels() == 1
                and source.getframerate() == 16000
                and source.getsampwidth() == 2
            )
            raw = source.readframes(source.getnframes())
        assert hashlib.sha256(raw).hexdigest() == row["pcm_sha256"], (
            "Frozen PCM changed"
        )
        return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768

    start = time.perf_counter()
    model = WhisperModel(
        str(args.model),
        device="cpu",
        compute_type="int8",
        cpu_threads=4,
        num_workers=1,
        local_files_only=True,
    )
    load = time.perf_counter() - start

    def transcribe(samples):
        segments, info = model.transcribe(
            samples,
            language="hi",
            task="transcribe",
            beam_size=5,
            temperature=0,
            condition_on_previous_text=False,
            initial_prompt=None,
            vad_filter=True,
            max_new_tokens=160,
        )
        return "".join(segment.text for segment in segments), info

    for row in dev:
        transcribe(audio(row))
    output = []
    for index, row in enumerate(test):
        samples = audio(row)
        started = time.perf_counter()
        error = None
        try:
            hypothesis, info = transcribe(samples)
            after_vad = info.duration_after_vad
        except Exception as exc:
            hypothesis, after_vad, error = "", None, type(exc).__name__
        output.append(
            {
                "id": row["id"],
                "reference": row["text"],
                "hypothesis": hypothesis,
                "speaker_group": row["speaker_group"],
                "pcm_sha256": row["pcm_sha256"],
                "seconds": row["seconds"],
                "inference_seconds": time.perf_counter() - started,
                "seconds_after_vad": after_vad,
                "error": error,
            }
        )
        if (index + 1) % 20 == 0:
            print(
                json.dumps(
                    {"label": args.label, "completed": index + 1, "total": len(test)}
                ),
                flush=True,
            )
    result = (
        score(output)
        if not args.latency_only
        else {
            "clips": len(output),
            "purpose": "dedicated warm latency; no accuracy selection",
        }
    )
    elapsed = [r["inference_seconds"] for r in output]
    result.update(
        label=args.label,
        engine=f"faster-whisper{faster_whisper.__version__}/CT2{ctranslate2.__version__}",
        compute_type="CPU int8",
        threads=4,
        beam_size=5,
        vad_filter=True,
        model_load_seconds=load,
        median_seconds=statistics.median(elapsed),
        p95_seconds=float(np.percentile(elapsed, 95)),
        max_seconds=max(elapsed),
        median_real_time_factor=statistics.median(
            r["inference_seconds"] / r["seconds"] for r in output
        ),
        peak_process_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        * 1024,
        model_binary_bytes=(args.model / "model.bin").stat().st_size,
        model_binary_sha256=file_hash(args.model / "model.bin"),
        model_directory_bytes=sum(
            p.stat().st_size for p in args.model.rglob("*") if p.is_file()
        ),
        warmup_dev_clips=len(dev),
        clip_errors=sum(bool(r["error"]) for r in output),
        phone_measured=False,
        evaluation_split="dev" if args.latency_only else args.split,
        corpus="Fixed dev latency subset"
        if args.latency_only
        else f"Frozen public MUCS {args.split}; pretrained exposure must be checked per candidate",
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    args.output.with_suffix(".jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in output),
        encoding="utf-8",
    )
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--latency-only", action="store_true")
    parser.add_argument("--split", choices=["dev", "test"], default="test")
    main(parser.parse_args())
