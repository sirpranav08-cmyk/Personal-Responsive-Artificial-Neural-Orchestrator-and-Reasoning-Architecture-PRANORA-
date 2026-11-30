"""Connect PRANAV's custom ByteBPE tokenizer to the existing Transformer.

This module deliberately leaves model/layers.py and model/pranav_llm.py unchanged.
"""
from __future__ import annotations

from typing import Optional

import torch

from model.pranav_llm import PranavLLM


def build_model_for_tokenizer(config, tokenizer) -> PranavLLM:
    """Set vocab_size to the tokenizer's actual size before constructing the model.

    IMPORTANT: call this before creating the model or loading model weights.
    A model checkpoint made with another vocabulary size is not compatible.
    """
    config.vocab_size = int(tokenizer.vocab_size)
    config.validate()
    return PranavLLM(config)


class PranavTextGenerator:
    """Small text interface around the existing PranavLLM + ByteBPE objects."""

    def __init__(self, model: PranavLLM, tokenizer, device: Optional[str] = None):
        self.model = model
        self.tokenizer = tokenizer
        self.device = torch.device(device or next(model.parameters()).device)
        self.model.to(self.device)

        if model.config.vocab_size != tokenizer.vocab_size:
            raise ValueError(
                f"Vocabulary mismatch: model={model.config.vocab_size}, "
                f"tokenizer={tokenizer.vocab_size}. Build a fresh model with "
                "build_model_for_tokenizer(config, tokenizer)."
            )

    @torch.no_grad()
    def generate(
        self,
        prompt: str,
        max_new_tokens: int = 40,
        temperature: float = 0.8,
        top_k: Optional[int] = 40,
    ) -> str:
        if temperature <= 0:
            raise ValueError("temperature must be greater than zero")

        self.model.eval()
        input_ids = self.tokenizer.encode(prompt, add_bos=True)
        if not input_ids:
            input_ids = [1]  # <bos>

        generated = torch.tensor([input_ids], dtype=torch.long, device=self.device)
        eos_id = 2  # fixed PRANAV tokenizer ID for <eos>

        for _ in range(max_new_tokens):
            context = generated[:, -self.model.config.context_length:]
            logits, _ = self.model(context)
            next_logits = logits[:, -1, :] / temperature

            if top_k is not None and top_k > 0:
                k = min(int(top_k), next_logits.size(-1))
                threshold = torch.topk(next_logits, k).values[:, -1, None]
                next_logits = next_logits.masked_fill(next_logits < threshold, float("-inf"))

            probabilities = torch.softmax(next_logits, dim=-1)
            next_id = torch.multinomial(probabilities, num_samples=1)
            generated = torch.cat((generated, next_id), dim=1)

            if int(next_id.item()) == eos_id:
                break

        # Return only newly generated tokens, not the original prompt.
        new_ids = generated[0, len(input_ids):].tolist()
        return self.tokenizer.decode(new_ids, skip_special_tokens=True)
