
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import torch

from config.model_config import ModelConfig
from tokenizer.tokenizer import ByteBPE
from model.tokenizer_bridge import (
    build_model_for_tokenizer,
    PranavTextGenerator,
)


def main():

    tokenizer_path = (
        PROJECT_ROOT / "tokenizer" / "pranav_tokenizer.json"
    )

    checkpoint_path = (
        PROJECT_ROOT / "checkpoints" / "pranav_best.pt"
    )

    # Verify required files
    if not tokenizer_path.exists():
        raise SystemExit("Tokenizer file not found!")

    if not checkpoint_path.exists():
        raise SystemExit(
            "Trained checkpoint not found!\n"
            "Run python -m training.train first."
        )

    # Load tokenizer
    tokenizer = ByteBPE.load(str(tokenizer_path))

    # Select device
    device = torch.device(
        "cuda" if torch.cuda.is_available() else "cpu"
    )

    # Read checkpoint
    checkpoint = torch.load(
        checkpoint_path,
        map_location=device,
        weights_only=True,
    )

    # Restore original model configuration
    config = ModelConfig(
        **checkpoint["model_config"]
    )

    # Ensure tokenizer vocabulary matches
    if config.vocab_size != tokenizer.vocab_size:
        raise ValueError(
            "Tokenizer/checkpoint vocabulary mismatch!"
        )

    # Build model
    model = build_model_for_tokenizer(
        config,
        tokenizer
    )

    # Load trained weights
    model.load_state_dict(
        checkpoint["model_state_dict"]
    )

    model.to(device)
    model.eval()

    # Create text generator
    generator = PranavTextGenerator(
        model,
        tokenizer,
        device=str(device)
    )

    print("\n================================")
    print("       PRANAV LLM READY")
    print("================================")
    print(f"Device: {device}")
    print(f"Vocabulary: {tokenizer.vocab_size}")
    print(f"Training step: {checkpoint['step']}")
    print(f"Validation loss: {checkpoint['val_loss']:.4f}")
    print("Type 'exit' to quit.")

    # Interactive chat loop
    while True:

        prompt = input("\nYou: ").strip()

        if prompt.lower() in ("exit", "quit"):
            print("PRANAV: Goodbye!")
            break

        if not prompt:
            continue

        answer = generator.generate(
            prompt,
            max_new_tokens=40,
            temperature=0.8,
            top_k=40
        )

        print("PRANAV:", answer)


if __name__ == "__main__":
    main()
