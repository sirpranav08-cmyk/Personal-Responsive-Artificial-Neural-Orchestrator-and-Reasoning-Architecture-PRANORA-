"""Upgrade and train PRANAV-LLM Pro (8 layers, d_model=384, 6 heads, 512 context).

Transfers existing knowledge from the best available smaller checkpoint
(pranav_ultron_best.pt -> pranav_sft_best.pt -> pranav_best.pt) via QKV-aware
Net2Net width expansion + progressive layer stacking, then trains on the
expanded ULTRON + knowledge + RAG-grounded SFT corpus.

Run from D:\\PRANORA\\PRANAV-LLM:
    .\\train-pro.bat
"""
from __future__ import annotations

import argparse
import math
import random
from pathlib import Path

import torch
from torch.utils.data import DataLoader

from config.model_config import ModelConfig
from model.tokenizer_bridge import PranavTextGenerator, build_model_for_tokenizer
from training.sft.dataset import SFTDataset, collate_sft_batch, load_tokenizer
from training.sft.train import calculate_loss, evaluate, save_checkpoint

ROOT = Path(__file__).resolve().parents[2]
CHECKPOINT_DIR = ROOT / "checkpoints" / "sft"
SOURCE_CANDIDATES = (
    CHECKPOINT_DIR / "pranav_ultron_best.pt",
    CHECKPOINT_DIR / "pranav_sft_best.pt",
    ROOT / "checkpoints" / "pranav_best.pt",
)
PRO_BEST_PATH = CHECKPOINT_DIR / "pranav_pro_best.pt"
PRO_LATEST_PATH = CHECKPOINT_DIR / "pranav_pro_latest.pt"


def _copy_2d(dst: torch.Tensor, src: torch.Tensor, scale: float = 1.0) -> torch.Tensor:
    out = dst.clone()
    r = min(out.size(0), src.size(0))
    c = min(out.size(1), src.size(1))
    out[:r, :c] = src[:r, :c] * scale
    return out


def expand_state_dict(
    target_model: torch.nn.Module,
    src_state: dict[str, torch.Tensor],
    src_layers: int,
    dst_layers: int,
) -> dict[str, torch.Tensor]:
    """QKV-aware width expansion and progressive layer stacking."""
    dst_state = target_model.state_dict()
    new_state: dict[str, torch.Tensor] = {}
    stack_ratio = max(1, dst_layers // max(1, src_layers))

    for name, dst_tensor in dst_state.items():
        if name == "token_embedding.weight" and name in src_state:
            new_state[name] = _copy_2d(dst_tensor, src_state[name])
        elif name == "lm_head.weight":
            # Tied to token_embedding.weight; assigned after loop if present.
            continue
        elif name == "final_norm.weight" and name in src_state:
            out = dst_tensor.clone()
            n = min(out.numel(), src_state[name].numel())
            out[:n] = src_state[name][:n]
            new_state[name] = out
        elif name.startswith("blocks."):
            parts = name.split(".", 2)
            dst_idx = int(parts[1])
            suffix = parts[2]
            src_idx = min(src_layers - 1, dst_idx // stack_ratio)
            src_key = f"blocks.{src_idx}.{suffix}"
            if src_key not in src_state:
                new_state[name] = dst_tensor.clone()
                continue

            src_tensor = src_state[src_key]
            is_stacked_extra = (dst_idx % stack_ratio) != 0

            if suffix == "attn.qkv.weight" and src_tensor.ndim == 2:
                # Split [3*d, d] cleanly along Q, K, V chunks
                sq, sk, sv = src_tensor.chunk(3, dim=0)
                dq, dk, dv = dst_tensor.chunk(3, dim=0)
                new_state[name] = torch.cat(
                    (_copy_2d(dq, sq), _copy_2d(dk, sk), _copy_2d(dv, sv)),
                    dim=0,
                )
            elif suffix in ("attn.out.weight", "mlp.down.weight") and src_tensor.ndim == 2:
                # Dampen freshly stacked residual blocks so step 0 starts near-identity
                scale = 0.15 if is_stacked_extra else 1.0
                new_state[name] = _copy_2d(dst_tensor, src_tensor, scale=scale)
            elif src_tensor.ndim == 2:
                new_state[name] = _copy_2d(dst_tensor, src_tensor)
            elif src_tensor.ndim == 1:
                out = dst_tensor.clone()
                n = min(out.numel(), src_tensor.numel())
                out[:n] = src_tensor[:n]
                new_state[name] = out
            else:
                new_state[name] = dst_tensor.clone()
        else:
            new_state[name] = dst_tensor.clone()

    if "token_embedding.weight" in new_state and "lm_head.weight" in dst_state:
        new_state["lm_head.weight"] = new_state["token_embedding.weight"]
    return new_state


def _pick_source_checkpoint() -> Path | None:
    for path in SOURCE_CANDIDATES:
        if path.is_file():
            return path
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Upgrade and train PRANAV-LLM Pro (8L/384D/512ctx).")
    parser.add_argument("--epochs", type=int, default=28)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--grad-accum", type=int, default=2)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--max-grad-norm", type=float, default=1.0)
    parser.add_argument("--num-threads", type=int, default=4)
    parser.add_argument("--d-model", type=int, default=384)
    parser.add_argument("--n-layers", type=int, default=8)
    parser.add_argument("--n-heads", type=int, default=6)
    parser.add_argument("--context-length", type=int, default=512)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--smoke-test", action="store_true")
    args = parser.parse_args()

    torch.set_num_threads(args.num_threads)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Device: {device} | PyTorch: {torch.__version__}")

    tokenizer = load_tokenizer()
    train_folders = {"ultron": "ultron", "ultron_pro": "ultron_pro"}
    val_folders = {"ultron": "ultron", "ultron_pro": "ultron_pro"}

    train_dataset = SFTDataset(split="train", max_length=args.context_length, folders=train_folders)
    val_dataset = SFTDataset(split="validation", max_length=args.context_length, folders=val_folders)

    train_loader = DataLoader(
        train_dataset,
        batch_size=args.batch_size,
        shuffle=True,
        collate_fn=collate_sft_batch,
        num_workers=0,
    )
    val_loader = DataLoader(
        val_dataset,
        batch_size=args.batch_size,
        shuffle=False,
        collate_fn=collate_sft_batch,
        num_workers=0,
    )

    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
    config = ModelConfig(
        vocab_size=tokenizer.vocab_size,
        context_length=args.context_length,
        d_model=args.d_model,
        n_layers=args.n_layers,
        n_heads=args.n_heads,
        dropout=0.05,
        rope_base=10000.0,
        bias=False,
    )
    model = build_model_for_tokenizer(config, tokenizer).to(device)
    param_count = sum(p.numel() for p in model.parameters())
    print(
        f"PRANAV-LLM Pro initialized: {param_count:,} params | "
        f"{config.n_layers}L / {config.d_model}D / {config.n_heads}H / ctx={config.context_length}"
    )

    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.02)

    start_epoch = 0
    global_step = 0
    best_val_loss = float("inf")

    if args.resume and PRO_LATEST_PATH.is_file():
        state = torch.load(PRO_LATEST_PATH, map_location=device, weights_only=False)
        model.load_state_dict(state["model_state_dict"], strict=True)
        optimizer.load_state_dict(state["optimizer_state_dict"])
        start_epoch = int(state.get("epoch", 0))
        global_step = int(state.get("step", 0))
        best_val_loss = float(state.get("best_val_loss", float("inf")))
        random.setstate(state["python_rng_state"])
        torch.set_rng_state(state["torch_rng_state"])
        print(f"Resumed PRANAV-LLM Pro at epoch {start_epoch}, step {global_step}")
    else:
        src_path = _pick_source_checkpoint()
        if src_path is not None:
            src_payload = torch.load(src_path, map_location=device, weights_only=False)
            if src_payload.get("vocab_size") == tokenizer.vocab_size:
                src_cfg = src_payload.get("model_config") or {}
                src_layers = int(src_cfg.get("n_layers") or src_cfg.get("num_layers") or 4)
                expanded = expand_state_dict(
                    model,
                    src_payload["model_state_dict"],
                    src_layers=src_layers,
                    dst_layers=config.n_layers,
                )
                model.load_state_dict(expanded, strict=True)
                print(f"Expanded weights from: {src_path.name} ({src_layers}L -> {config.n_layers}L)")
            else:
                print("Source checkpoint vocab differs; starting Pro weights fresh.")
        else:
            print("No smaller checkpoint found; starting Pro weights fresh.")

    if args.smoke_test:
        model.train()
        batch = next(iter(train_loader))
        optimizer.zero_grad(set_to_none=True)
        loss = calculate_loss(model, batch, device)
        loss.backward()
        grad_norm = torch.nn.utils.clip_grad_norm_(model.parameters(), args.max_grad_norm)
        optimizer.step()
        print(f"Pro smoke test passed | params={param_count:,} | loss={loss.item():.4f} | grad={float(grad_norm):.4f}")
        return

    steps_per_epoch = max(1, math.ceil(len(train_loader) / max(1, args.grad_accum)))
    total_steps = max(1, (args.epochs - start_epoch) * steps_per_epoch)
    warmup_steps = max(5, int(total_steps * 0.08))

    def lr_lambda(step: int) -> float:
        if step < warmup_steps:
            return float(step + 1) / float(warmup_steps)
        progress = min(1.0, float(step - warmup_steps) / float(max(1, total_steps - warmup_steps)))
        return 0.1 + 0.9 * 0.5 * (1.0 + math.cos(math.pi * progress))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda=lr_lambda)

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
            PRO_LATEST_PATH, model, optimizer, completed_epoch,
            global_step, best_val_loss, config, args,
        )
        improved_val = val_loss < best_val_loss
        if improved_val:
            best_val_loss = val_loss
        if improved_val or (avg_train_loss < 0.25 and completed_epoch == args.epochs):
            save_checkpoint(
                PRO_BEST_PATH, model, optimizer, completed_epoch,
                global_step, best_val_loss, config, args,
            )

        print(
            f"Epoch {completed_epoch}/{args.epochs} | Step {global_step} | "
            f"Train loss {avg_train_loss:.4f} | Val loss {val_loss:.4f} | "
            f"Best val {best_val_loss:.4f}"
        )

    model.eval()
    gen = PranavTextGenerator(model, tokenizer, device=str(device))
    for prompt in ("Who are you?", "tell me about agi", "Why use Rust instead of Python?"):
        reply = gen.generate(
            f"User: {prompt}\nAssistant:",
            max_new_tokens=128,
            temperature=0.1,
            top_k=1,
            repetition_penalty=1.12,
        )
        print(f"\n[Sample] User: {prompt}\n[Sample] PRANAV-Pro: {reply.strip()}")

    print("\nPRANAV-LLM Pro training completed.")
    print("Best Pro checkpoint:", PRO_BEST_PATH)


if __name__ == "__main__":
    main()
