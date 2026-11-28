"""Native Android project-test runner; no UI automation or microphone recording.

The serial is a command argument, never a committed constant or result field.
Public recordings are copied only after checking the frozen PCM hashes.
"""

import argparse
import hashlib
import json
import math
import re
import statistics
import subprocess
import time
import wave
from pathlib import Path

from metrics import score


def selection(rows, split, count):
    selected = [row for row in rows if row["split"] == split]
    if not 1 <= count <= len(selected):
        raise ValueError(
            "Clip count must be positive and available in the frozen split"
        )
    return sorted(
        selected, key=lambda row: hashlib.sha256(row["id"].encode()).hexdigest()
    )[:count]


def audio_context(seconds, policy):
    if policy == "full":
        return 0  # Upstream default: 1500 encoder positions / 30 seconds.
    # 50 encoder positions/s plus half a second padding, rounded upward.
    # No samples are cropped; this changes padding/positional context and needs dev validation.
    return min(1500, max(128, math.ceil((seconds + 0.5) * 50 / 32) * 32))


def parse_resources(text):
    fields = {}
    for name, pattern, scale in [
        ("process_seconds", r"Real time \(s\):\s+([\d.]+)", 1),
        ("peak_rss_bytes", r"Max RSS \(KiB\):\s+(\d+)", 1024),
        ("model_load_seconds", r"load time\s*=\s*([\d.]+) ms", 0.001),
        ("native_total_seconds", r"total time\s*=\s*([\d.]+) ms", 0.001),
        ("encode_seconds", r"encode time\s*=\s*([\d.]+) ms", 0.001),
    ]:
        found = re.search(pattern, text)
        if found:
            fields[name] = float(found[1]) * scale
    return fields


def main(args):
    root = args.study.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)  # Never overwrite an earlier take.
    rows = [
        json.loads(line)
        for line in (root / "data/manifest.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    chosen = selection(rows, args.split, args.count)
    remote = args.remote
    if not re.fullmatch(r"/data/local/tmp/[A-Za-z0-9_-]+", remote):
        raise ValueError("Use one explicit, task-owned Android test directory")
    prefix = [str(args.adb), "-s", args.serial]

    def adb(*commands, timeout=120):
        result = subprocess.run(
            prefix + list(commands),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        if result.returncode:
            raise RuntimeError(result.stderr or result.stdout)
        return result.stdout

    contract = {
        "purpose": "Physical Android CPU file inference; not phone-mic, UI or pupil testing",
        "selection": "SHA256(id) ascending within frozen split, before decoding",
        "split": args.split,
        "requested_clips": args.count,
        "ids": [row["id"] for row in chosen],
        "threads": 4,
        "beam": args.beam,
        "language": "hi",
        "temperature": 0,
        "temperature_fallback": False,
        "prompt": None,
        "previous_context": 0,
        "vad": False,
        "audio_context": args.context,
        "runtime": "whisper.cpp Q5_0 CPU",
        "cold_definition": "Each clip launches a process; OS file cache is not flushed",
        "network": "Native runner contains no network inference path; phone connectivity unchanged",
    }
    (output / "contract.json").write_text(
        json.dumps(contract, indent=2), encoding="utf-8"
    )

    def metadata():
        return adb(
            "shell",
            "getprop ro.product.model; getprop ro.build.version.release; getprop ro.build.version.sdk; "
            "grep -E 'MemTotal|MemAvailable' /proc/meminfo; dumpsys battery | grep -E 'level:|temperature:|USB powered:'; "
            "dumpsys thermalservice | grep -E 'Thermal Status:'",
        )

    (output / "before.txt").write_text(metadata(), encoding="utf-8")
    results = []
    for index, row in enumerate(chosen):
        path = (root / row["audio"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Audio escapes frozen study root")
        with wave.open(str(path)) as source:
            assert (
                source.getnchannels(),
                source.getframerate(),
                source.getsampwidth(),
            ) == (1, 16000, 2)
            pcm = source.readframes(source.getnframes())
        assert hashlib.sha256(pcm).hexdigest() == row["pcm_sha256"]
        name = f"{args.split}-{index:03d}"
        adb("push", str(path), f"{remote}/{name}.wav")
        started = time.perf_counter()
        context = audio_context(row["seconds"], args.context)
        command = (
            f"cd {remote} && toybox time -v ./whisper-cli -m model-q5.bin -f {name}.wav "
            f"-l hi -t 4 -bs {args.beam} -bo {args.beam} -tp 0 -nf -mc 0 -ac {context} -ng -oj -of {name} "
            f"> {name}.stdout 2> {name}.stderr"
        )
        adb("shell", command, timeout=180)
        host_elapsed = time.perf_counter() - started
        raw = adb("shell", f"cat {remote}/{name}.json")
        stderr = adb("shell", f"cat {remote}/{name}.stderr")
        (output / f"{name}.json").write_text(raw, encoding="utf-8")
        (output / f"{name}.stderr").write_text(stderr, encoding="utf-8")
        response = json.loads(raw)
        result = {
            key: row[key] for key in ("id", "speaker_group", "pcm_sha256", "seconds")
        }
        result.update(
            reference=row["text"],
            hypothesis="".join(turn["text"] for turn in response["transcription"]),
            audio_context=context,
            host_round_trip_seconds=host_elapsed,
            **parse_resources(stderr),
        )
        assert "process_seconds" in result and "peak_rss_bytes" in result, (
            "Missing Android measurements"
        )
        results.append(result)
        with (output / "rows.jsonl").open("a", encoding="utf-8") as target:
            target.write(json.dumps(result, ensure_ascii=False) + "\n")
        print(
            json.dumps(
                {
                    "completed": index + 1,
                    "total": len(chosen),
                    "process_seconds": result["process_seconds"],
                }
            ),
            flush=True,
        )
    (output / "after.txt").write_text(metadata(), encoding="utf-8")
    elapsed = sorted(row["process_seconds"] for row in results)
    summary = score(results)
    summary.update(
        contract=contract,
        median_process_seconds=statistics.median(elapsed),
        p95_process_seconds=elapsed[max(0, math.ceil(0.95 * len(elapsed)) - 1)],
        peak_process_rss_bytes=max(row["peak_rss_bytes"] for row in results),
        median_real_time_factor=statistics.median(
            row["process_seconds"] / row["seconds"] for row in results
        ),
        median_audio_seconds=statistics.median(row["seconds"] for row in results),
    )
    (output / "summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--adb", type=Path, required=True)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--remote", required=True)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--split", choices=["dev", "test"], default="test")
    parser.add_argument("--count", type=int, default=32)
    parser.add_argument("--beam", type=int, choices=[1, 5], default=5)
    parser.add_argument("--context", choices=["full", "adaptive"], default="full")
    main(parser.parse_args())
