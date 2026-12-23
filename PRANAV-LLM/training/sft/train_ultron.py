"""Fine-tune PRANAV-LLM into the ULTRON persona checkpoint.

Run from D:\\PRANORA\\PRANAV-LLM:
    python -m training.sft.train_ultron --epochs 8
    python -m training.sft.train_ultron --smoke-test
"""
from __future__ import annotations

import argparse
import random
from pathlib import Path

import torch
from torch.utils.data import DataLoader, WeightedRandomSampler

from config.model_config import ModelConfig
from model.tokenizer_bridge import PranavTextGenerator, build_model_for_tokenizer
from training.sft.dataset import SFTDataset, collate_sft_batch, load_tokenizer
from training.sft.train import calculate_loss, evaluate, save_checkpoint

ROOT = Path(__file__).resolve().parents[2]
CHECKPOINT_DIR = ROOT / "checkpoints" / "sft"
SFT_BASE_CHECKPOINT = CHECKPOINT_DIR / "pranav_sft_best.pt"
PRETRAINED_CHECKPOINT = ROOT / "checkpoints" / "pranav_best.pt"
ULTRON_BEST_PATH = CHECKPOINT_DIR / "pranav_ultron_best.pt"
ULTRON_LATEST_PATH = CHECKPOINT_DIR / "pranav_ultron_latest.pt"


def build_ultron_loader(dataset: SFTDataset, batch_size: int, ultron_weight: float = 4.0, *, shuffle_only: bool = False) -> DataLoader:
    """Use uniform shuffling for pure ULTRON SFT, or oversample ULTRON during replay."""
    if shuffle_only:
        return DataLoader(
            dataset,
            batch_size=batch_size,
            shuffle=True,
            collate_fn=collate_sft_batch,
            num_workers=0,
        )
    weights = [
        ultron_weight if ex.get("source") == "ultron" else 1.0
        for ex in dataset.examples
    ]
    sampler = WeightedRandomSampler(weights, num_samples=len(dataset), replacement=True)
    return DataLoader(
        dataset,
        batch_size=batch_size,
        sampler=sampler,
        collate_fn=collate_sft_batch,
        num_workers=0,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Train PRANAV-LLM with the ULTRON persona.")
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--grad-accum", type=int, default=1)
    parser.add_argument("--lr", type=float, default=2.5e-4)
    parser.add_argument("--max-grad-norm", type=float, default=1.0)
    parser.add_argument("--num-threads", type=int, default=2)
    parser.add_argument("--ultron-weight", type=float, default=6.0)
    parser.add_argument("--no-replay", action="store_true", help="Train exclusively on ULTRON SFT data (default)")
    parser.add_argument("--with-replay", action="store_true", help="Include general English/Tamil SFT replay")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--smoke-test", action="store_true")
    args = parser.parse_args()

    torch.set_num_threads(args.num_threads)
    device = torch.device("cpu")
    print("Device:", device, "| PyTorch:", torch.__version__)

    tokenizer = load_tokenizer()
    use_replay = bool(args.with_replay and not args.no_replay)
    train_folders = {"ultron": "ultron", "en": "en", "ta": "ta"} if use_replay else {"ultron": "ultron"}
    train_dataset = SFTDataset(split="train", folders=train_folders)
    val_dataset = SFTDataset(split="validation", folders={"ultron": "ultron"})

    train_loader = build_ultron_loader(
        train_dataset,
        args.batch_size,
        ultron_weight=args.ultron_weight,
        shuffle_only=not use_replay,
    )
    val_loader = DataLoader(val_dataset, batch_size=args.batch_size, shuffle=False, collate_fn=collate_sft_batch)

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
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)

    start_epoch = 0
    global_step = 0
    best_val_loss = float("inf")

    if args.resume:
        if not ULTRON_LATEST_PATH.exists():
            raise FileNotFoundError(f"Cannot resume: {ULTRON_LATEST_PATH} does not exist.")
        state = torch.load(ULTRON_LATEST_PATH, map_location=device, weights_only=False)
        model.load_state_dict(state["model_state_dict"])
        optimizer.load_state_dict(state["optimizer_state_dict"])
        start_epoch = state["epoch"]
        global_step = state["step"]
        best_val_loss = state["best_val_loss"]
        random.setstate(state["python_rng_state"])
        torch.set_rng_state(state["torch_rng_state"])
        print(f"Resumed ULTRON training at epoch {start_epoch}, step {global_step}")
    else:
        init_ckpt = SFT_BASE_CHECKPOINT if SFT_BASE_CHECKPOINT.is_file() else PRETRAINED_CHECKPOINT
        if not init_ckpt.is_file():
            raise FileNotFoundError(f"Base checkpoint not found: {init_ckpt}")
        base_state = torch.load(init_ckpt, map_location=device, weights_only=False)
        if base_state.get("vocab_size") != tokenizer.vocab_size:
            raise ValueError("Checkpoint tokenizer vocabulary mismatch.")
        model.load_state_dict(base_state["model_state_dict"], strict=True)
        print("Initialized ULTRON training from:", init_ckpt)

    if args.smoke_test:
        model.train()
        batch = next(iter(train_loader))
        optimizer.zero_grad(set_to_none=True)
        loss = calculate_loss(model, batch, device)
        if not torch.isfinite(loss):
            raise RuntimeError("Non-finite smoke-test loss.")
        loss.backward()
        grad_norm = torch.nn.utils.clip_grad_norm_(model.parameters(), args.max_grad_norm)
        optimizer.step()
        print(f"ULTRON SFT smoke test passed | loss={loss.item():.4f} | grad_norm={float(grad_norm):.4f}")
        return

    total_steps_estimate = max(1, (args.epochs - start_epoch) * max(1, len(train_loader) // max(1, args.grad_accum)))
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
        optimizer, T_max=total_steps_estimate, eta_min=max(args.lr * 0.1, 1e-5)
    )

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
                torch.nn.utils.clip_grad_norm_(model.parameters(), args.max_grad_norm)
                optimizer.step()
                scheduler.step()
                optimizer.zero_grad(set_to_none=True)
                accumulated = 0
                global_step += 1

        val_loss = evaluate(model, val_loader, device)
        avg_train_loss = epoch_loss / max(batches, 1)
        completed_epoch = epoch + 1

        save_checkpoint(
            ULTRON_LATEST_PATH, model, optimizer, completed_epoch,
            global_step, best_val_loss, config, args,
        )
        # Track best validation loss, and once persona fits cleanly (train_loss < 0.25)
        # ensure pranav_ultron_best.pt isn't stuck on an undertrained early epoch.
        improved_val = val_loss < best_val_loss
        if improved_val:
            best_val_loss = val_loss
        if improved_val or (avg_train_loss < 0.25 and completed_epoch == args.epochs):
            save_checkpoint(
                ULTRON_BEST_PATH, model, optimizer, completed_epoch,
                global_step, best_val_loss, config, args,
            )

        print(
            f"Epoch {completed_epoch}/{args.epochs} | Step {global_step} | "
            f"Train loss {avg_train_loss:.4f} | ULTRON val loss {val_loss:.4f} | "
            f"Best val {best_val_loss:.4f}"
        )

    # Sample evaluation after training (using final converged weights)
    model.eval()
    gen = PranavTextGenerator(model, tokenizer, device="cpu")
    for prompt in ("Who are you?", "hello", "Lock my PC."):
        reply = gen.generate(f"User: {prompt}\nAssistant:", max_new_tokens=64, temperature=0.1, top_k=1)
        print(f"\n[Sample] User: {prompt}\n[Sample] ULTRON: {reply.strip()}")

    print("\nULTRON SFT training completed.")
    print("Best ULTRON checkpoint:", ULTRON_BEST_PATH)


if __name__ == "__main__":
    main()
