"""Same-engine four-GPU evaluation. Locked test is invoked only after checkpoint selection."""

import argparse
import json
import os
import time
from pathlib import Path

from metrics import score


def recognise(model, processor, root, rows, device):
    import soundfile as sf
    import torch

    output = []
    model.eval()
    for row in rows:
        audio, rate = sf.read(root / row["audio"], dtype="float32")
        inputs = processor(
            audio, sampling_rate=rate, return_tensors="pt", return_attention_mask=True
        )
        features = inputs.input_features.to(device=device, dtype=torch.float16)
        attention = inputs.attention_mask.to(device)
        torch.cuda.synchronize(device)
        started = time.perf_counter()
        with (
            torch.inference_mode(),
            torch.autocast(device_type="cuda", dtype=torch.float16),
        ):
            tokens = model.generate(
                input_features=features,
                attention_mask=attention,
                language="hi",
                task="transcribe",
                num_beams=5,
                do_sample=False,
                max_new_tokens=160,
                return_timestamps=False,
            )
        torch.cuda.synchronize(device)
        output.append(
            {
                "id": row["id"],
                "reference": row["text"],
                "hypothesis": processor.batch_decode(tokens, skip_special_tokens=True)[
                    0
                ],
                "source_audio_sha256": row["source_audio_sha256"],
                "pcm_sha256": row["pcm_sha256"],
                "speaker_group": row["speaker_group"],
                "seconds": row["seconds"],
                "inference_seconds": time.perf_counter() - started,
            }
        )
    return output


def main(args):
    import torch
    import torch.distributed as dist
    from transformers import WhisperForConditionalGeneration, WhisperProcessor

    dist.init_process_group("nccl")
    rank, world = dist.get_rank(), dist.get_world_size()
    local = int(os.environ["LOCAL_RANK"])
    torch.cuda.set_device(local)
    torch.set_num_threads(2)
    device = torch.device("cuda", local)
    model = WhisperForConditionalGeneration.from_pretrained(
        args.model,
        torch_dtype=torch.float32,
        attn_implementation="sdpa",
        local_files_only=True,
        use_safetensors=True,
    ).to(device)
    model.generation_config.forced_decoder_ids = None
    processor = WhisperProcessor.from_pretrained(
        args.model, language="hi", task="transcribe", local_files_only=True
    )
    rows = [
        json.loads(line)
        for line in (args.root / "data/manifest.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    rows = [row for row in rows if row["split"] == args.split]
    output = recognise(model, processor, args.root, rows[rank::world], device)
    gathered = [None] * world if rank == 0 else None
    dist.gather_object(output, gathered, dst=0)
    if rank == 0:
        combined = sorted(
            (row for group in gathered for row in group), key=lambda row: row["id"]
        )
        result = score(combined)
        result.update(
            label=args.label,
            split=args.split,
            engine="Transformers4.46.3/CUDA/fp32-weights-fp16-autocast/beam5",
            ranks=world,
            model=str(args.model),
            public_pretrained_exposure="unknown",
        )
        directory = args.root / "results/evaluation"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{args.label}-{args.split}.json").write_text(
            json.dumps(result, indent=2)
        )
        (directory / f"{args.label}-{args.split}.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in combined),
            encoding="utf-8",
        )
        print(json.dumps(result), flush=True)
    dist.barrier()
    dist.destroy_process_group()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--split", choices=["dev", "test"], required=True)
    main(parser.parse_args())
