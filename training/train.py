"""Four-GPU LoRA; no locked test access, no cache pruning, no application promotion."""

import argparse
import json
import math
import os
import random
import time
from pathlib import Path

from metrics import score
from prepare import status
from evaluate import recognise


def main(args):
    import numpy as np
    import torch
    import torch.distributed as dist
    from peft import LoraConfig, get_peft_model
    from torch.nn.parallel import DistributedDataParallel
    from torch.utils.data import DataLoader, Dataset, DistributedSampler
    from transformers import (
        WhisperForConditionalGeneration,
        WhisperProcessor,
        get_linear_schedule_with_warmup,
    )

    config = json.loads((args.root / "source/run-config.json").read_text())
    training = config["training"]
    dist.init_process_group("nccl")
    rank, world = dist.get_rank(), dist.get_world_size()
    assert world == training["gpus"] == 4, "Training must actually use four ranks/GPUs"
    local = int(os.environ["LOCAL_RANK"])
    torch.cuda.set_device(local)
    torch.set_num_threads(2)
    device = torch.device("cuda", local)
    random.seed(config["seed"] + rank)
    np.random.seed(config["seed"] + rank)
    torch.manual_seed(config["seed"])
    root = args.root
    source = config["models"][training["base"]]
    processor = WhisperProcessor.from_pretrained(
        root / "models" / training["base"], language="hi", task="transcribe"
    )
    model = WhisperForConditionalGeneration.from_pretrained(
        root / "models" / training["base"],
        torch_dtype=torch.float32,
        attn_implementation="sdpa",
        use_safetensors=True,
        local_files_only=True,
    )
    model.config.use_cache = False
    model.generation_config.forced_decoder_ids = None
    model = get_peft_model(
        model,
        LoraConfig(
            r=training["lora_r"],
            lora_alpha=training["lora_alpha"],
            lora_dropout=training["lora_dropout"],
            target_modules=training["target_modules"],
            bias="none",
        ),
    )
    model.peft_config["default"].base_model_name_or_path = source["repo"]
    model.peft_config["default"].revision = source["revision"]
    model.gradient_checkpointing_enable(
        gradient_checkpointing_kwargs={"use_reentrant": False}
    )
    model = model.to(device)
    wrapped = DistributedDataParallel(
        model, device_ids=[local], find_unused_parameters=False
    )
    rows = [
        json.loads(line)
        for line in (root / "data/manifest.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    train_rows = [row for row in rows if row["split"] == "train"]
    dev_rows = [row for row in rows if row["split"] == "dev"]
    assert not {r["speaker_group"] for r in train_rows} & {
        r["speaker_group"] for r in dev_rows
    }
    output = root / "results" / args.attempt
    if rank == 0:
        output.mkdir(parents=True, exist_ok=True)
    dist.barrier()

    class Clips(Dataset):
        def __len__(self):
            return len(train_rows)

        def __getitem__(self, index):
            row = train_rows[index]
            features = np.load(root / row["features"], allow_pickle=False).astype(
                np.float32
            )
            labels = processor.tokenizer(row["text"]).input_ids
            return torch.from_numpy(features), labels

    def collate(batch):
        features = torch.stack([b[0] for b in batch])
        labels = processor.tokenizer.pad(
            [{"input_ids": b[1]} for b in batch], return_tensors="pt"
        )
        values = labels.input_ids.masked_fill(labels.attention_mask.ne(1), -100)
        if (values[:, 0] == model.config.decoder_start_token_id).all():
            values = values[:, 1:]
        return features, values

    sampler = DistributedSampler(
        Clips(), num_replicas=world, rank=rank, seed=config["seed"], shuffle=True
    )
    loader = DataLoader(
        Clips(),
        sampler=sampler,
        batch_size=training["batch_per_rank"],
        num_workers=0,
        collate_fn=collate,
    )
    accumulation = training["gradient_accumulation"]
    maximum = min(
        training["maximum_updates_per_attempt"],
        2 * math.ceil(len(loader) / accumulation),
    )
    optimizer = torch.optim.AdamW(
        [p for p in model.parameters() if p.requires_grad],
        lr=args.lr,
        weight_decay=0.01,
    )
    scheduler = get_linear_schedule_with_warmup(
        optimizer, min(25, maximum // 10), maximum
    )
    scaler = torch.amp.GradScaler("cuda")
    baseline = json.loads(
        (root / "results/evaluation/baseline-hindi-small-dev.json").read_text()
    )["wer"]
    best, best_path = float("inf"), None
    step = minibatches = epoch = 0
    started = time.monotonic()
    torch.cuda.reset_peak_memory_stats(device)
    log = []
    optimizer.zero_grad(set_to_none=True)
    stop_run = False
    while step < maximum:
        sampler.set_epoch(epoch)
        wrapped.train()
        for features, labels in loader:
            with torch.autocast(device_type="cuda", dtype=torch.float16):
                loss = wrapped(
                    input_features=features.to(device), labels=labels.to(device)
                ).loss
            if not torch.isfinite(loss):
                raise RuntimeError("Non-finite training loss; no silent success")
            scaler.scale(loss / accumulation).backward()
            minibatches += 1
            if minibatches % accumulation:
                continue
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(
                [p for p in model.parameters() if p.requires_grad], 1.0
            )
            old_scale = scaler.get_scale()
            scaler.step(optimizer)
            scaler.update()
            skipped = scaler.get_scale() < old_scale
            optimizer.zero_grad(set_to_none=True)
            if skipped:
                continue
            scheduler.step()
            step += 1
            average = loss.detach().clone()
            dist.all_reduce(average)
            average /= world
            if rank == 0 and (step == 1 or step % 10 == 0):
                item = {
                    "update": step,
                    "loss": float(average),
                    "seconds": time.monotonic() - started,
                    "attempt": args.attempt,
                    "lr": args.lr,
                    "actual_world_size": world,
                }
                log.append(item)
                status(root, "training", **item)
            time_limit = torch.tensor(
                [time.monotonic() - started > 1800], device=device
            )
            dist.broadcast(time_limit, src=0)
            evaluate = (
                step % training["evaluate_every_updates"] == 0
                or step == maximum
                or bool(time_limit.item())
            )
            if evaluate:
                # Generate on every rank. Disable checkpointing during generation and restore training afterwards.
                model.eval()
                model.gradient_checkpointing_disable()
                model.config.use_cache = True
                predictions = recognise(
                    model, processor, root, dev_rows[rank::world], device
                )
                gathered = [None] * world if rank == 0 else None
                dist.gather_object(predictions, gathered, dst=0)
                if rank == 0:
                    combined = [r for group in gathered for r in group]
                    measured = score(combined)
                    checkpoint = output / f"update-{step:05d}"
                    model.save_pretrained(checkpoint, safe_serialization=True)
                    processor.save_pretrained(checkpoint)
                    torch.save(
                        {
                            "optimizer": optimizer.state_dict(),
                            "scheduler": scheduler.state_dict(),
                            "scaler": scaler.state_dict(),
                            "update": step,
                            "epoch": epoch,
                        },
                        checkpoint / "training-state.pt",
                    )
                    (checkpoint / "dev.json").write_text(json.dumps(measured, indent=2))
                    (checkpoint / "dev-predictions.jsonl").write_text(
                        "".join(
                            json.dumps(r, ensure_ascii=False) + "\n" for r in combined
                        ),
                        encoding="utf-8",
                    )
                    if measured["wer"] < best:
                        best, best_path = measured["wer"], str(checkpoint)
                    summary = {
                        "attempt": args.attempt,
                        "updates": step,
                        "lr": args.lr,
                        "baseline_dev_wer": baseline,
                        "best_dev_wer": best,
                        "best_checkpoint": best_path,
                        "world_size": world,
                        "global_batch": world
                        * training["batch_per_rank"]
                        * accumulation,
                        "training_clips": len(train_rows),
                        "dev_clips": len(dev_rows),
                        "trainable_parameters": sum(
                            p.numel() for p in model.parameters() if p.requires_grad
                        ),
                        "total_parameters": sum(p.numel() for p in model.parameters()),
                        "seconds": time.monotonic() - started,
                        "test_consulted": False,
                    }
                    (output / "summary.json").write_text(json.dumps(summary, indent=2))
                    (root / "results/latest-checkpoint.json").write_text(
                        json.dumps({"attempt": args.attempt, "updates": step})
                    )
                    (output / "progress.json").write_text(json.dumps(log, indent=2))
                    status(root, "validation", **summary)
                model.config.use_cache = False
                model.gradient_checkpointing_enable(
                    gradient_checkpointing_kwargs={"use_reentrant": False}
                )
                wrapped.train()
                dist.barrier()
            stop_run = step >= maximum or bool(time_limit.item())
            if stop_run:
                break
        epoch += 1
        if stop_run:
            break
    memory = {
        "rank": rank,
        "gpu": torch.cuda.get_device_name(local),
        "peak_allocated_bytes": torch.cuda.max_memory_allocated(device),
        "minibatches": minibatches,
        "updates": step,
    }
    gathered = [None] * world if rank == 0 else None
    dist.gather_object(memory, gathered, dst=0)
    if rank == 0:
        (output / "ranks.json").write_text(json.dumps(gathered, indent=2))
    dist.barrier()
    dist.destroy_process_group()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--attempt", required=True)
    parser.add_argument("--lr", type=float, required=True)
    main(parser.parse_args())
