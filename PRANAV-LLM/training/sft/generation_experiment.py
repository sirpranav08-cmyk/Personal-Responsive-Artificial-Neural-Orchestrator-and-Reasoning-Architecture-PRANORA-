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
from tokenizer.tokenizer import ByteBPE
from training.sft.dataset import SFTDataset, collate_sft_batch
from training.sft.train import calculate_loss


SEED = 42
STEPS = 100
LEARNING_RATE = 1e-4
DEVICE = torch.device("cpu")
MAX_NEW_TOKENS = 100

TEST_PROMPTS = [
    ("English", "User: What is a binary search tree?\nAssistant:"),
    ("English", "User: Why is the sky blue?\nAssistant:"),
    ("Tamil", "User: மரம் ஏன் முக்கியமானது?\nAssistant:"),
    ("Tamil", "User: நீர் ஏன் அவசியம்?\nAssistant:"),
]


def set_seed(seed):
    random.seed(seed)
    torch.manual_seed(seed)


def greedy_generate(model, tokenizer, prompt):
    model.eval()

    ids = tokenizer.encode(prompt, add_bos=True)
    generated = torch.tensor([ids], dtype=torch.long, device=DEVICE)

    with torch.no_grad():
        for _ in range(MAX_NEW_TOKENS):
            context = generated[:, -model.config.context_length:]
            logits, _ = model(context)
            next_id = torch.argmax(logits[:, -1, :], dim=-1).view(1, 1)

            if next_id.item() == 2:
                break

            generated = torch.cat((generated, next_id), dim=1)

    new_ids = generated[0, len(ids):].tolist()
    return tokenizer.decode(new_ids, skip_special_tokens=True)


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
    tokenizer = ByteBPE.load("tokenizer/pranav_tokenizer.json")

    train_dataset = SFTDataset(split="train")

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

    model = PranavLLM(config).to(DEVICE)
    model.load_state_dict(checkpoint["model_state_dict"])

    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=LEARNING_RATE,
        weight_decay=0.01,
    )

    print("\n===== TRAINING =====")
    print("Learning rate:", LEARNING_RATE)
    print("Optimizer steps:", STEPS)

    model.train()
    optimizer.zero_grad(set_to_none=True)

    iterator = iter(fixed_batches)

    for step in range(1, STEPS + 1):
        losses = []

        for _ in range(4):
            batch = next(iterator)
            loss = calculate_loss(model, batch, DEVICE)
            (loss / 4).backward()
            losses.append(loss.item())

        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()
        optimizer.zero_grad(set_to_none=True)

        if step % 20 == 0:
            print(
                f"Step {step}/{STEPS} | "
                f"Loss: {sum(losses) / 4:.4f}"
            )

    print("\n===== GREEDY GENERATION RESULTS =====")

    for language, prompt in TEST_PROMPTS:
        print("\nLanguage:", language)
        print("PROMPT:", prompt)
        print("RESPONSE:", greedy_generate(model, tokenizer, prompt))

    print("\n===== SAFETY =====")
    print("Checkpoint saving: False")
    print("Original checkpoint was not modified.")
    print("Generation experiment completed.")


if __name__ == "__main__":
    main()
