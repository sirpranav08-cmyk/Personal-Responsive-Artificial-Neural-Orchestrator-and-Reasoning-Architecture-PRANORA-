
import argparse
import random
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import torch

from config.model_config import ModelConfig
from tokenizer.tokenizer import ByteBPE
from model.tokenizer_bridge import build_model_for_tokenizer
from training.dataset import load_dataset, get_batch


def evaluate(model, documents, batch_size, seq_length, device, eval_iters=5):
    model.eval()
    losses = []

    with torch.no_grad():
        for _ in range(eval_iters):
            x, y = get_batch(
                documents,
                batch_size,
                seq_length,
                device
            )

            _, loss = model(x, targets=y)
            losses.append(loss.item())

    model.train()
    return sum(losses) / len(losses)


def main():
    parser = argparse.ArgumentParser(
        description="Train PRANAV LLM"
    )

    parser.add_argument("--steps", type=int, default=1000)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--sequence-length", type=int, default=32)
    parser.add_argument("--learning-rate", type=float, default=3e-4)
    parser.add_argument("--eval-every", type=int, default=10)

    args = parser.parse_args()

    if args.steps < 1:
        raise ValueError("Steps must be positive")

    if args.batch_size < 1:
        raise ValueError("Batch size must be positive")

    if args.sequence_length < 2 or args.sequence_length > 256:
        raise ValueError("Sequence length must be between 2 and 256")

    if args.eval_every < 1:
        raise ValueError("Evaluation interval must be positive")

    torch.manual_seed(42)
    random.seed(42)

    device = torch.device(
        "cuda" if torch.cuda.is_available() else "cpu"
    )

    print(f"Training device: {device}")

    # Load tokenizer
    tokenizer_path = (
        PROJECT_ROOT / "tokenizer" / "pranav_tokenizer.json"
    )

    tokenizer = ByteBPE.load(str(tokenizer_path))

    print("Tokenizer loaded")
    print("Vocabulary:", tokenizer.vocab_size)

    # Load document-level training and validation sets
    train_documents, val_documents = load_dataset(
        PROJECT_ROOT / "data",
        tokenizer
    )

    # Check that documents are long enough for batching
    train_eligible = [
        doc for doc in train_documents
        if len(doc) > args.sequence_length
    ]

    val_eligible = [
        doc for doc in val_documents
        if len(doc) > args.sequence_length
    ]

    if not train_eligible:
        raise ValueError(
            "No training document is long enough. "
            "Add more text or reduce sequence length."
        )

    if not val_eligible:
        raise ValueError(
            "No validation document is long enough. "
            "Add more validation text or reduce sequence length."
        )

    print("Eligible training documents:", len(train_eligible))
    print("Eligible validation documents:", len(val_eligible))

    # Initialize model
    config = ModelConfig()
    model = build_model_for_tokenizer(config, tokenizer)
    model = model.to(device)

    print("PRANAV Transformer initialized")
    print("Parameters:", sum(p.numel() for p in model.parameters()))

    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=args.learning_rate
    )

    checkpoint_dir = PROJECT_ROOT / "checkpoints"
    checkpoint_dir.mkdir(parents=True, exist_ok=True)

    best_val_loss = float("inf")

    print("\nStarting PRANAV training...\n")

    for step in range(1, args.steps + 1):
        model.train()

        x, y = get_batch(
            train_eligible,
            args.batch_size,
            args.sequence_length,
            device
        )

        optimizer.zero_grad(set_to_none=True)

        _, loss = model(x, targets=y)

        loss.backward()

        torch.nn.utils.clip_grad_norm_(
            model.parameters(),
            max_norm=1.0
        )

        optimizer.step()

        if step % args.eval_every == 0 or step == 1 or step == args.steps:
            val_loss = evaluate(
                model,
                val_eligible,
                args.batch_size,
                args.sequence_length,
                device
            )

            print(
                f"Step {step:4d}/{args.steps} | "
                f"Train Loss: {loss.item():.4f} | "
                f"Val Loss: {val_loss:.4f}"
            )

            checkpoint = {
                "step": step,
                "model_state_dict": model.state_dict(),
                "optimizer_state_dict": optimizer.state_dict(),
                "model_config": vars(config),
                "vocab_size": tokenizer.vocab_size,
                "train_loss": loss.item(),
                "val_loss": val_loss,
            }

            torch.save(
                checkpoint,
                checkpoint_dir / "pranav_latest.pt"
            )

            if val_loss < best_val_loss:
                best_val_loss = val_loss

                torch.save(
                    checkpoint,
                    checkpoint_dir / "pranav_best.pt"
                )

                print("Best checkpoint updated!")

    print("\nPRANAV training completed!")
    print(f"Best validation loss: {best_val_loss:.4f}")
    print("Checkpoints:", checkpoint_dir)


if __name__ == "__main__":
    main()
