import copy
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import torch
from torch.utils.data import DataLoader

from config.model_config import ModelConfig
from model.pranav_llm import PranavLLM
from training.sft.dataset import SFTDataset, collate_sft_batch
from training.sft.train import calculate_loss


SEED = 42
STEPS = 100
LEARNING_RATES = [1e-5, 1e-4]
DEVICE = torch.device("cpu")


def set_seed(seed):
    random.seed(seed)
    torch.manual_seed(seed)


def evaluate(model, loader):
    model.eval()
    total_loss = 0.0
    batches = 0

    with torch.no_grad():
        for batch in loader:
            total_loss += calculate_loss(model, batch, DEVICE).item()
            batches += 1

    model.train()
    return total_loss / batches


def main():
    torch.set_num_threads(2)
    set_seed(SEED)

    print("Loading original checkpoint...")
    checkpoint = torch.load(
        "checkpoints/pranav_best.pt",
        map_location=DEVICE,
        weights_only=True,
    )

    config = ModelConfig(**checkpoint["model_config"])

    train_dataset = SFTDataset(split="train")
    validation_dataset = SFTDataset(split="validation")

    # Precompute batches once so both experiments use identical data.
    batch_generator = torch.Generator().manual_seed(SEED)
    fixed_indices = torch.randint(
        len(train_dataset),
        (STEPS * 4,),
        generator=batch_generator,
    ).tolist()

    fixed_batches = [
        collate_sft_batch([train_dataset[index]])
        for index in fixed_indices
    ]

    validation_loader = DataLoader(
        validation_dataset,
        batch_size=1,
        shuffle=False,
        collate_fn=collate_sft_batch,
    )

    # Cache the exact initial weights.
    initial_model = PranavLLM(config)
    initial_model.load_state_dict(checkpoint["model_state_dict"])
    initial_weights = copy.deepcopy(initial_model.state_dict())
    del initial_model

    results = []

    for lr in LEARNING_RATES:
        print("\n" + "=" * 55)
        print(f"EXPERIMENT: learning_rate={lr}")
        print("=" * 55)

        set_seed(SEED)

        model = PranavLLM(config).to(DEVICE)
        model.load_state_dict(initial_weights)

        optimizer = torch.optim.AdamW(
            model.parameters(),
            lr=lr,
            weight_decay=0.01,
        )

        initial_val = evaluate(model, validation_loader)
        model.train()

        optimizer.zero_grad(set_to_none=True)
        total_train_loss = 0.0

        iterator = iter(fixed_batches)

        for step in range(1, STEPS + 1):
            batch_losses = []

            for _ in range(4):
                batch = next(iterator)
                loss = calculate_loss(model, batch, DEVICE)
                (loss / 4).backward()
                batch_losses.append(loss.item())

            torch.nn.utils.clip_grad_norm_(
                model.parameters(),
                max_norm=1.0,
            )

            optimizer.step()
            optimizer.zero_grad(set_to_none=True)

            step_loss = sum(batch_losses) / 4
            total_train_loss += step_loss

            if step % 20 == 0:
                print(
                    f"Step {step}/{STEPS} | "
                    f"Train loss: {step_loss:.4f}"
                )

        final_train = total_train_loss / STEPS
        final_val = evaluate(model, validation_loader)

        print(f"Initial validation loss: {initial_val:.4f}")
        print(f"Average training loss:   {final_train:.4f}")
        print(f"Final validation loss:   {final_val:.4f}")

        results.append((lr, initial_val, final_train, final_val))

        del model, optimizer

    print("\n===== LEARNING RATE COMPARISON =====")
    for lr, initial_val, train_loss, val_loss in results:
        print(
            f"LR={lr:.0e} | "
            f"Initial val={initial_val:.4f} | "
            f"Train={train_loss:.4f} | "
            f"Final val={val_loss:.4f}"
        )

    print("\nNo checkpoints were saved or modified.")


if __name__ == "__main__":
    main()
