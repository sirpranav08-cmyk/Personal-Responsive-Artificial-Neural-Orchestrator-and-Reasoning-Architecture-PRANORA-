
from pathlib import Path
import random
import torch


def read_documents(folder, tokenizer):
    """Read and tokenize top-level text files in a folder."""
    folder = Path(folder)

    if not folder.exists():
        raise FileNotFoundError(
            f"Dataset folder not found: {folder}"
        )

    files = sorted(folder.glob("*.txt"))
    documents = []

    for file in files:
        text = file.read_text(
            encoding="utf-8",
            errors="replace"
        ).strip()

        if text:
            token_ids = tokenizer.encode(
                text,
                add_bos=True,
                add_eos=True
            )
            documents.append(token_ids)

    return documents


def load_dataset(data_dir, tokenizer):
    """
    Load training and validation documents separately.

    Training:
        data/*.txt

    Validation:
        data/validation/*.txt
    """
    data_path = Path(data_dir)
    validation_path = data_path / "validation"

    train_documents = read_documents(
        data_path,
        tokenizer
    )

    val_documents = read_documents(
        validation_path,
        tokenizer
    )

    if not train_documents:
        raise ValueError(
            "No training documents found in data/."
        )

    if not val_documents:
        raise ValueError(
            "No validation documents found in data/validation/."
        )

    train_tokens = sum(len(doc) for doc in train_documents)
    val_tokens = sum(len(doc) for doc in val_documents)

    print(f"Training documents: {len(train_documents)}")
    print(f"Validation documents: {len(val_documents)}")
    print(f"Training tokens: {train_tokens}")
    print(f"Validation tokens: {val_tokens}")

    return train_documents, val_documents


def get_batch(documents, batch_size, sequence_length, device):
    """Create next-token batches without crossing document boundaries."""

    eligible = [
        doc for doc in documents
        if len(doc) > sequence_length
    ]

    if not eligible:
        raise ValueError(
            "No document is long enough for the selected sequence length."
        )

    x_batch = []
    y_batch = []

    for _ in range(batch_size):
        doc = random.choice(eligible)

        start = random.randint(
            0,
            len(doc) - sequence_length - 1
        )

        x = doc[start:start + sequence_length]
        y = doc[start + 1:start + sequence_length + 1]

        x_batch.append(torch.tensor(x, dtype=torch.long))
        y_batch.append(torch.tensor(y, dtype=torch.long))

    return (
        torch.stack(x_batch).to(device),
        torch.stack(y_batch).to(device)
    )
