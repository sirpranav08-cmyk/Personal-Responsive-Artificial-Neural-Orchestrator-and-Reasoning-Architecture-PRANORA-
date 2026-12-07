import argparse
import random
from pathlib import Path

import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader, WeightedRandomSampler

from config.model_config import ModelConfig
from model.tokenizer_bridge import build_model_for_tokenizer
from training.sft.dataset import (
    SFTDataset,
    collate_sft_batch,
    load_tokenizer,
)

ROOT = Path(__file__).resolve().parents[2]
BASE_CHECKPOINT = ROOT / "checkpoints" / "pranav_best.pt"
CHECKPOINT_DIR = ROOT / "checkpoints" / "sft"
IGNORE_INDEX = -100


def save_checkpoint(path, model, optimizer, epoch, step,
                    best_val_loss, config, args):
    payload = {
        "format": "pranav-sft-v1",
        "epoch": epoch,
        "step": step,
        "model_state_dict": model.state_dict(),
        "optimizer_state_dict": optimizer.state_dict(),
        "model_config": vars(config),
        "vocab_size": config.vocab_size,
        "best_val_loss": best_val_loss,
        "training_args": vars(args),
        "python_rng_state": random.getstate(),
        "torch_rng_state": torch.get_rng_state(),
    }

    temp_path = path.with_suffix(path.suffix + ".tmp")
    torch.save(payload, temp_path)
    temp_path.replace(path)


def calculate_loss(model, batch, device):
    input_ids = batch["input_ids"].to(device)
    labels = batch["labels"].to(device)

    logits, _ = model(input_ids)

    shift_logits = logits[:, :-1, :].contiguous()
    shift_labels = labels[:, 1:].contiguous()

    if not (shift_labels != IGNORE_INDEX).any():
        raise RuntimeError("Batch has no supervised assistant tokens.")

    loss = F.cross_entropy(
        shift_logits.view(-1, shift_logits.size(-1)),
        shift_labels.view(-1),
        ignore_index=IGNORE_INDEX,
    )

    return loss


@torch.no_grad()
def evaluate(model, loader, device):
    model.eval()
    total_loss = 0.0
    total_batches = 0

    for batch in loader:
        loss = calculate_loss(model, batch, device)
        total_loss += loss.item()
        total_batches += 1

    if total_batches == 0:
        raise RuntimeError("Validation loader is empty.")

    return total_loss / total_batches


def build_balanced_loader(dataset, batch_size, workers=0):
    languages = [x["language"] for x in dataset.examples]
    counts = {
        language: languages.count(language)
        for language in set(languages)
    }

    weights = [
        1.0 / counts[language]
        for language in languages
    ]

    sampler = WeightedRandomSampler(
        weights,
        num_samples=len(dataset),
        replacement=True,
    )

    return DataLoader(
        dataset,
        batch_size=batch_size,
        sampler=sampler,
        collate_fn=collate_sft_batch,
        num_workers=workers,
    )


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--grad-accum", type=int, default=4)
    parser.add_argument("--lr", type=float, default=1e-5)
    parser.add_argument("--max-grad-norm", type=float, default=1.0)
    parser.add_argument("--num-threads", type=int, default=2)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--smoke-test", action="store_true")

    args = parser.parse_args()

    if args.epochs < 1 or args.batch_size < 1 or args.grad_accum < 1:
        raise ValueError("Epochs, batch size and grad accumulation must be positive.")

    torch.set_num_threads(args.num_threads)
    device = torch.device("cpu")

    print("Device:", device)
    print("PyTorch:", torch.__version__)

    tokenizer = load_tokenizer()

    train_dataset = SFTDataset(split="train")
    val_dataset = SFTDataset(split="validation")

    if not train_dataset.examples or not val_dataset.examples:
        raise RuntimeError("Training or validation dataset is empty.")

    train_loader = build_balanced_loader(
        train_dataset, args.batch_size
    )

    val_loader = DataLoader(
        val_dataset,
        batch_size=args.batch_size,
        shuffle=False,
        collate_fn=collate_sft_batch,
    )

    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)

    config = ModelConfig(
        vocab_size=tokenizer.vocab_size,
        context_length=256,
        d_model=256,
        n_layers=4,
        n_heads=4,
        dropout=0.0,
        rope_base=10000.0,
        bias=False,
    )

    model = build_model_for_tokenizer(config, tokenizer).to(device)

    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=args.lr,
        weight_decay=0.01,
    )

    start_epoch = 0
    global_step = 0
    best_val_loss = float("inf")

    latest_path = CHECKPOINT_DIR / "pranav_sft_latest.pt"
    best_path = CHECKPOINT_DIR / "pranav_sft_best.pt"

    if args.resume:
        if not latest_path.exists():
            raise FileNotFoundError(
                "Cannot resume: SFT latest checkpoint does not exist."
            )

        state = torch.load(
            latest_path,
            map_location=device,
            weights_only=False,
        )

        if state.get("format") != "pranav-sft-v1":
            raise ValueError("Unrecognized SFT checkpoint format.")

        model.load_state_dict(state["model_state_dict"])
        optimizer.load_state_dict(state["optimizer_state_dict"])
        start_epoch = state["epoch"]
        global_step = state["step"]
        best_val_loss = state["best_val_loss"]

        random.setstate(state["python_rng_state"])
        torch.set_rng_state(state["torch_rng_state"])

        print("Resumed epoch:", start_epoch)
        print("Resumed step:", global_step)

    else:
        if not BASE_CHECKPOINT.exists():
            raise FileNotFoundError(BASE_CHECKPOINT)

        base_state = torch.load(
            BASE_CHECKPOINT,
            map_location=device,
            weights_only=True,
        )

        if base_state.get("vocab_size") != tokenizer.vocab_size:
            raise ValueError("Base checkpoint tokenizer mismatch.")

        if base_state.get("model_config") != vars(config):
            raise ValueError("Base checkpoint model configuration mismatch.")

        model.load_state_dict(base_state["model_state_dict"])

        print("Initialized from:", BASE_CHECKPOINT)
        print("Original checkpoint remains unchanged.")

    if args.smoke_test:
        model.train()
        batch = next(iter(train_loader))
        optimizer.zero_grad(set_to_none=True)

        loss = calculate_loss(model, batch, device)

        if not torch.isfinite(loss):
            raise RuntimeError("Non-finite smoke-test loss.")

        loss.backward()

        grad_norm = torch.nn.utils.clip_grad_norm_(
            model.parameters(), args.max_grad_norm
        )

        optimizer.step()

        print("Smoke-test loss:", loss.item())
        print("Gradient norm:", float(grad_norm))
        print("Smoke-test optimizer step completed.")
        print("No checkpoint was saved.")
        print("SFT SMOKE TEST PASSED")
        return

    for epoch in range(start_epoch, args.epochs):
        model.train()
        optimizer.zero_grad(set_to_none=True)

        accumulated = 0
        epoch_loss = 0.0
        batches = 0

        for batch_index, batch in enumerate(train_loader):
            loss = calculate_loss(model, batch, device)
            (loss / args.grad_accum).backward()

            accumulated += 1
            epoch_loss += loss.item()
            batches += 1

            if accumulated == args.grad_accum or batch_index == len(train_loader) - 1:
                torch.nn.utils.clip_grad_norm_(
                    model.parameters(), args.max_grad_norm
                )

                optimizer.step()
                optimizer.zero_grad(set_to_none=True)

                accumulated = 0
                global_step += 1

        val_loss = evaluate(model, val_loader, device)
        avg_train_loss = epoch_loss / max(batches, 1)

        completed_epoch = epoch + 1

        save_checkpoint(
            latest_path,
            model,
            optimizer,
            completed_epoch,
            global_step,
            best_val_loss,
            config,
            args,
        )

        if val_loss < best_val_loss:
            best_val_loss = val_loss

            save_checkpoint(
                best_path,
                model,
                optimizer,
                completed_epoch,
                global_step,
                best_val_loss,
                config,
                args,
            )

        print(
            f"Epoch {completed_epoch}/{args.epochs} | "
            f"Step {global_step} | "
            f"Train loss {avg_train_loss:.4f} | "
            f"Validation loss {val_loss:.4f} | "
            f"Best validation {best_val_loss:.4f}"
        )

    print("SFT training completed.")
    print("Latest:", latest_path)
    print("Best:", best_path)


if __name__ == "__main__":
    main()
