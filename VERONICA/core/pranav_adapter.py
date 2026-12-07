from __future__ import annotations

import sys
import asyncio
import threading
from pathlib import Path

import torch

PRANAV_ROOT = Path(__file__).resolve().parents[2] / "PRANAV-LLM"
CHECKPOINT = PRANAV_ROOT / "checkpoints" / "pranav_best.pt"
TOKENIZER_FILE = PRANAV_ROOT / "tokenizer" / "pranav_tokenizer.json"

_instance = None
_lock = threading.Lock()


class PranavAdapter:
    def __init__(self):
        if not PRANAV_ROOT.is_dir():
            raise FileNotFoundError(f"PRANAV directory not found: {PRANAV_ROOT}")

        if not CHECKPOINT.is_file():
            raise FileNotFoundError(f"Checkpoint not found: {CHECKPOINT}")

        if not TOKENIZER_FILE.is_file():
            raise FileNotFoundError(f"Tokenizer not found: {TOKENIZER_FILE}")

        sys.path.insert(0, str(PRANAV_ROOT))

        from config.model_config import ModelConfig
        from model.pranav_llm import PranavLLM
        from model.tokenizer_bridge import PranavTextGenerator
        from tokenizer.tokenizer import ByteBPE

        torch.set_num_threads(2)

        checkpoint = torch.load(
            CHECKPOINT,
            map_location="cpu",
            weights_only=False
        )

        config = ModelConfig(**checkpoint["model_config"])
        tokenizer = ByteBPE.load(TOKENIZER_FILE)

        if tokenizer.vocab_size != checkpoint["vocab_size"]:
            raise ValueError("Tokenizer and checkpoint vocabulary do not match")

        self.model = PranavLLM(config)
        self.model.load_state_dict(
            checkpoint["model_state_dict"],
            strict=True
        )
        self.model.eval()

        self.generator = PranavTextGenerator(
            self.model,
            tokenizer,
            device="cpu"
        )

        print(
            f"[PRANAV] Loaded successfully | "
            f"Step: {checkpoint['step']} | "
            f"Vocabulary: {tokenizer.vocab_size} | CPU"
        )

    def generate(self, prompt: str, system: str = "") -> str:
        full_prompt = ""

        if system:
            full_prompt += system.strip() + "\n\n"

        full_prompt += "User: " + prompt.strip() + "\nAssistant:"

        return self.generator.generate(
            full_prompt,
            max_new_tokens=48,
            temperature=0.8,
            top_k=40
        )


def get_pranav():
    global _instance

    with _lock:
        if _instance is None:
            _instance = PranavAdapter()

    return _instance


async def generate(prompt: str, system: str = "") -> str:
    adapter = await asyncio.to_thread(get_pranav)
    return await asyncio.to_thread(adapter.generate, prompt, system)
