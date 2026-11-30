
"""Train PRANAV's byte-level BPE tokenizer using training files only."""

from __future__ import annotations

import argparse
from pathlib import Path

from tokenizer import ByteBPE


def read_text_files(paths: list[Path]):
    """Read .txt files directly inside supplied folders.

    Deliberately does not recurse into subfolders such as validation/.
    """
    for path in paths:
        if path.is_file():
            if path.suffix.lower() == ".txt":
                yield path.read_text(
                    encoding="utf-8",
                    errors="replace"
                )

        elif path.is_dir():
            for file_path in sorted(path.glob("*.txt")):
                yield file_path.read_text(
                    encoding="utf-8",
                    errors="replace"
                )


def main():
    parser = argparse.ArgumentParser(
        description="Train PRANAV's tokenizer using training text."
    )

    parser.add_argument(
        "--input",
        nargs="+",
        default=["data"],
        help="Text files or folders containing top-level .txt files"
    )
    parser.add_argument("--vocab-size", type=int, default=8000)
    parser.add_argument("--min-frequency", type=int, default=2)
    parser.add_argument("--max-input-chars", type=int, default=2_000_000)
    parser.add_argument(
        "--output",
        default="tokenizer/pranav_tokenizer.json"
    )

    args = parser.parse_args()

    input_paths = [Path(item) for item in args.input]
    available = [path for path in input_paths if path.exists()]

    if not available:
        raise SystemExit("No training text files or folders found.")

    texts = list(read_text_files(available))
    texts = [text for text in texts if text.strip()]

    if not texts:
        raise SystemExit("No non-empty training text found.")

    print(f"Training on {len(texts)} training file(s)...")

    tokenizer = ByteBPE.train(
        texts,
        vocab_size=args.vocab_size,
        min_frequency=args.min_frequency,
        max_input_chars=args.max_input_chars,
    )

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    tokenizer.save(output)

    print(f"Tokenizer saved to: {output}")
    print(f"Actual vocabulary size: {tokenizer.vocab_size}")
    print("Validation files were excluded.")
    print("Special token IDs: PAD=0, BOS=1, EOS=2, UNK=3")


if __name__ == "__main__":
    main()
