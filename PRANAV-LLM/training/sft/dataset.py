import json
from pathlib import Path

import torch
from torch.utils.data import Dataset

ROOT = Path(__file__).resolve().parents[2]
TOKENIZER_PATH = ROOT / "tokenizer" / "pranav_tokenizer.json"

LANGUAGE_DIRS = {
    "en": "en",
    "ta": "ta",
}

PAD_ID = 0
BOS_ID = 1
EOS_ID = 2
IGNORE_INDEX = -100
MAX_CONTEXT = 256


def load_tokenizer():
    import sys
    sys.path.insert(0, str(ROOT))

    from tokenizer.tokenizer import ByteBPE
    return ByteBPE.load(str(TOKENIZER_PATH))


class SFTDataset(Dataset):
    """
    Assistant-only supervised fine-tuning dataset.

    User prompt tokens are masked with -100.
    Assistant response tokens and EOS are supervised.
    """

    def __init__(self, split="train", max_length=MAX_CONTEXT, folders=None):
        if split not in ("train", "validation"):
            raise ValueError("split must be train or validation")

        self.tokenizer = load_tokenizer()
        self.max_length = max_length
        self.examples = []

        active_folders = folders if folders is not None else LANGUAGE_DIRS
        for source_key, folder in active_folders.items():
            path = ROOT / "data" / "sft" / folder / f"{split}.jsonl"

            if not path.exists():
                continue

            with path.open("r", encoding="utf-8") as file:
                for line_number, line in enumerate(file, 1):
                    if not line.strip():
                        continue

                    try:
                        item = json.loads(line)
                    except json.JSONDecodeError as error:
                        raise ValueError(
                            f"Invalid JSON: {path}, line {line_number}"
                        ) from error

                    self._add_example(item, source_key, path, line_number)

        if split == "train" and not self.examples:
            raise RuntimeError("No SFT training examples were found.")

        print(
            f"SFT {split}: {len(self.examples)} examples | "
            f"English: {sum(x['language'] == 'en' for x in self.examples)} | "
            f"Tamil: {sum(x['language'] == 'ta' for x in self.examples)}"
        )

    def _add_example(self, item, source_key, path, line_number):
        if not isinstance(item, dict):
            raise ValueError(f"Invalid example in {path}:{line_number}")

        item_lang = item.get("language")
        if source_key in ("en", "ta") and item_lang != source_key:
            raise ValueError(
                f"Language mismatch in {path}:{line_number}"
            )
        if item_lang not in ("en", "ta"):
            raise ValueError(
                f"Invalid language '{item_lang}' in {path}:{line_number}"
            )

        user = item.get("user")
        assistant = item.get("assistant")

        if not isinstance(user, str) or not isinstance(assistant, str):
            raise ValueError(
                f"Missing user/assistant text in {path}:{line_number}"
            )

        user = user.strip()
        assistant = assistant.strip()

        if not user or not assistant:
            raise ValueError(
                f"Empty user/assistant text in {path}:{line_number}"
            )

        context = item.get("context")
        if isinstance(context, str) and context.strip():
            prompt = f"Context: {context.strip()}\nUser: {user}\nAssistant:"
        else:
            prompt = f"User: {user}\nAssistant:"
        response = " " + assistant

        prompt_ids = self.tokenizer.encode(
            prompt,
            add_bos=True,
            add_eos=False
        )

        response_ids = self.tokenizer.encode(
            response,
            add_bos=False,
            add_eos=False
        )

        input_ids = prompt_ids + response_ids + [EOS_ID]

        if len(input_ids) > self.max_length:
            raise ValueError(
                f"Example exceeds {self.max_length} tokens: "
                f"{path}:{line_number} ({len(input_ids)} tokens)"
            )

        labels = (
            [IGNORE_INDEX] * len(prompt_ids)
            + response_ids
            + [EOS_ID]
        )

        if not any(x != IGNORE_INDEX for x in labels[1:]):
            raise ValueError(
                f"No assistant targets available: {path}:{line_number}"
            )

        self.examples.append({
            "input_ids": input_ids,
            "labels": labels,
            "language": item_lang,
            "source": source_key,
        })

    def __len__(self):
        return len(self.examples)

    def __getitem__(self, index):
        item = self.examples[index]

        return {
            "input_ids": torch.tensor(
                item["input_ids"], dtype=torch.long
            ),
            "labels": torch.tensor(
                item["labels"], dtype=torch.long
            ),
            "language": item["language"],
        }


def collate_sft_batch(batch):
    """Pad sequences while masking padding from the loss."""

    max_length = max(
        item["input_ids"].size(0)
        for item in batch
    )

    batch_size = len(batch)

    input_ids = torch.full(
        (batch_size, max_length),
        PAD_ID,
        dtype=torch.long
    )

    labels = torch.full(
        (batch_size, max_length),
        IGNORE_INDEX,
        dtype=torch.long
    )

    languages = []

    for index, item in enumerate(batch):
        length = item["input_ids"].size(0)

        input_ids[index, :length] = item["input_ids"]
        labels[index, :length] = item["labels"]

        languages.append(item["language"])

    return {
        "input_ids": input_ids,
        "labels": labels,
        "languages": languages,
    }


if __name__ == "__main__":
    from torch.utils.data import DataLoader

    dataset = SFTDataset(split="train")

    loader = DataLoader(
        dataset,
        batch_size=2,
        shuffle=True,
        collate_fn=collate_sft_batch
    )

    batch = next(iter(loader))

    print("\n===== SFT LOADER TEST =====")
    print("Input shape:", tuple(batch["input_ids"].shape))
    print("Label shape:", tuple(batch["labels"].shape))
    print("Languages:", batch["languages"])

    supervised = (batch["labels"][:, 1:] != IGNORE_INDEX).sum().item()
    masked = (batch["labels"][:, 1:] == IGNORE_INDEX).sum().item()

    print("Supervised target tokens:", supervised)
    print("Masked target positions:", masked)

    assert batch["input_ids"].shape == batch["labels"].shape
    assert supervised > 0

    print("\nSFT DATASET LOADER TEST PASSED")
