from __future__ import annotations

import sys
import asyncio
import threading
from pathlib import Path

import torch

PRANAV_ROOT = Path(__file__).resolve().parents[2] / "PRANAV-LLM"
PRO_CHECKPOINT = PRANAV_ROOT / "checkpoints" / "sft" / "pranav_pro_best.pt"
ULTRON_CHECKPOINT = PRANAV_ROOT / "checkpoints" / "sft" / "pranav_ultron_best.pt"
SFT_CHECKPOINT = PRANAV_ROOT / "checkpoints" / "sft" / "pranav_sft_best.pt"
BASE_CHECKPOINT = PRANAV_ROOT / "checkpoints" / "pranav_best.pt"


def resolve_checkpoint() -> Path:
    if PRO_CHECKPOINT.is_file():
        return PRO_CHECKPOINT
    if ULTRON_CHECKPOINT.is_file():
        return ULTRON_CHECKPOINT
    if SFT_CHECKPOINT.is_file():
        return SFT_CHECKPOINT
    return BASE_CHECKPOINT


CHECKPOINT = resolve_checkpoint()
TOKENIZER_FILE = PRANAV_ROOT / "tokenizer" / "pranav_tokenizer.json"

_instance = None
_lock = threading.Lock()


class PranavAdapter:
    def __init__(self, checkpoint_path: Path | None = None):
        self.checkpoint_path = checkpoint_path or resolve_checkpoint()
        if not PRANAV_ROOT.is_dir():
            raise FileNotFoundError(f"PRANAV directory not found: {PRANAV_ROOT}")

        if not self.checkpoint_path.is_file():
            raise FileNotFoundError(f"Checkpoint not found: {self.checkpoint_path}")

        if not TOKENIZER_FILE.is_file():
            raise FileNotFoundError(f"Tokenizer not found: {TOKENIZER_FILE}")

        if str(PRANAV_ROOT) not in sys.path:
            sys.path.insert(0, str(PRANAV_ROOT))

        from config.model_config import ModelConfig
        from model.pranav_llm import PranavLLM
        from model.tokenizer_bridge import PranavTextGenerator
        from tokenizer.tokenizer import ByteBPE

        torch.set_num_threads(2)

        checkpoint = torch.load(
            self.checkpoint_path,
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
        self.cag_mag = None
        try:
            from core.pranav_cag_mag import CagMagEngine
            self.cag_mag = CagMagEngine(PRANAV_ROOT)
            if int(getattr(config, "context_length", 256)) >= 512:
                self.cag_mag.init_kv_prefix(self.generator)
        except Exception:
            self.cag_mag = None

        print(
            f"[PRANAV] Loaded {self.checkpoint_path.name} | "
            f"Step: {checkpoint['step']} | "
            f"Layers: {config.n_layers} | Dim: {config.d_model} | "
            f"Ctx: {config.context_length} | Vocabulary: {tokenizer.vocab_size} | CPU"
        )

    def cag_mag_stats(self) -> dict:
        if self.cag_mag is not None:
            return self.cag_mag.get_stats()
        return {"mode": "standard"}

    def generate(
        self,
        prompt: str,
        system: str = "",
        *,
        max_new_tokens: int = 220,
        temperature: float = 0.1,
        top_k: int = 1,
        use_rag: bool = True,
        memories: list[dict] | None = None,
        history: list[dict] | None = None,
    ) -> str:
        user_text = (prompt or "").strip()
        prefix_key = None
        ctx_len = int(getattr(self.model.config, "context_length", 256))

        if self.cag_mag is not None and not (user_text.startswith("User:") and user_text.endswith("Assistant:")):
            mag_direct = self.cag_mag.resolve_mag_turn(user_text, memories=memories, history=history)
            if mag_direct is not None:
                self.cag_mag.record_turn(user_text, mag_direct)
                return mag_direct
            cached = self.cag_mag.cache_lookup(user_text, memories=memories, history=history)
            if cached is not None:
                return cached
            full_prompt, prefix_key = self.cag_mag.build_prompt(
                user_text,
                context_length=ctx_len,
                memories=memories,
                history=history,
                allow_context_block=use_rag,
            )
        elif user_text.startswith("User:") and user_text.endswith("Assistant:"):
            full_prompt = user_text
        else:
            full_prompt = f"User: {user_text}\nAssistant:"

        # Only prepend short custom instructions if the prompt fits safely inside context_length.
        if system and system.strip() and "Context:" not in full_prompt and prefix_key is None:
            system_text = system.strip()
            if len(self.generator.tokenizer.encode(system_text)) <= 40:
                full_prompt = system_text + "\n\n" + full_prompt

        safe_temp = max(0.05, min(float(temperature), 0.35))
        text = self.generator.generate(
            full_prompt,
            max_new_tokens=max_new_tokens,
            temperature=safe_temp,
            top_k=top_k,
            repetition_penalty=1.12,
            cag_prefix_key=prefix_key,
        )
        cleaned = text.rstrip("\ufffd").strip()
        if self.cag_mag is not None and cleaned and not (user_text.startswith("User:") and user_text.endswith("Assistant:")):
            self.cag_mag.cache_store(user_text, cleaned, memories=memories, history=history)
            self.cag_mag.record_turn(user_text, cleaned)
        return cleaned


def get_pranav(force_reload: bool = False):
    global _instance, CHECKPOINT

    with _lock:
        latest = resolve_checkpoint()
        CHECKPOINT = latest
        if force_reload or _instance is None or _instance.checkpoint_path != latest:
            _instance = PranavAdapter(checkpoint_path=latest)

    return _instance


async def generate(prompt: str, system: str = "") -> str:
    adapter = await asyncio.to_thread(get_pranav)
    return await asyncio.to_thread(adapter.generate, prompt, system)
