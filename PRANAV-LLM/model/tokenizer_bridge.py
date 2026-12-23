from __future__ import annotations
from typing import Optional
import torch
from model.pranav_llm import PranavLLM
def build_model_for_tokenizer(config, tokenizer) -> PranavLLM:
    config.vocab_size = int(tokenizer.vocab_size)
    config.validate()
    return PranavLLM(config)


class PranavTextGenerator:
    def __init__(self, model: PranavLLM, tokenizer, device: Optional[str] = None):
        self.model = model
        self.tokenizer = tokenizer
        self.device = torch.device(device or next(model.parameters()).device)
        self.model.to(self.device)
        self._cag_prefixes: dict[str, tuple[list[int], list[tuple[torch.Tensor, torch.Tensor]]]] = {}

        if model.config.vocab_size != tokenizer.vocab_size:
            raise ValueError(
                f"Vocabulary mismatch: model={model.config.vocab_size}, "
                f"tokenizer={tokenizer.vocab_size}. Build a fresh model with "
                "build_model_for_tokenizer(config, tokenizer)."
            )

    @torch.no_grad()
    def build_cag_prefix(self, prefix_text: str, cache_key: str = "default") -> int:
        """Pre-compute and cache KV states for a reusable CAG knowledge/system prefix."""
        self.model.eval()
        prefix_ids = self.tokenizer.encode(prefix_text, add_bos=True)
        max_prefix = max(8, int(self.model.config.context_length) // 2)
        if len(prefix_ids) > max_prefix:
            prefix_ids = prefix_ids[:max_prefix]
        tensor_ids = torch.tensor([prefix_ids], dtype=torch.long, device=self.device)
        past_kv = self.model.prefill_cache(tensor_ids)
        self._cag_prefixes[cache_key] = (prefix_ids, past_kv)
        return len(prefix_ids)

    def _sample_next_token(
        self,
        next_logits: torch.Tensor,
        recent_ids: list[int],
        temperature: float,
        top_k: Optional[int],
        top_p: Optional[float],
        repetition_penalty: float,
    ) -> torch.Tensor:
        logits = next_logits.clone()
        if repetition_penalty and repetition_penalty > 1.0:
            for tok_id in set(recent_ids[-64:]):
                if tok_id < logits.size(-1):
                    val = logits[0, tok_id]
                    logits[0, tok_id] = val / repetition_penalty if val > 0 else val * repetition_penalty

        if temperature <= 0.05 or top_k == 1:
            return torch.argmax(logits, dim=-1, keepdim=True)

        logits = logits / temperature
        if top_k is not None and top_k > 0:
            k = min(int(top_k), logits.size(-1))
            threshold = torch.topk(logits, k).values[:, -1, None]
            logits = logits.masked_fill(logits < threshold, float("-inf"))

        if top_p is not None and 0.0 < top_p < 1.0:
            sorted_logits, sorted_indices = torch.sort(logits, descending=True)
            cumulative_probs = torch.cumsum(torch.softmax(sorted_logits, dim=-1), dim=-1)
            sorted_mask = cumulative_probs > top_p
            sorted_mask[..., 1:] = sorted_mask[..., :-1].clone()
            sorted_mask[..., 0] = False
            remove_mask = sorted_mask.scatter(1, sorted_indices, sorted_mask)
            logits = logits.masked_fill(remove_mask, float("-inf"))

        probabilities = torch.softmax(logits, dim=-1)
        return torch.multinomial(probabilities, num_samples=1)

    @torch.no_grad()
    def generate(
        self,
        prompt: str,
        max_new_tokens: int = 128,
        temperature: float = 0.8,
        top_k: Optional[int] = 40,
        top_p: Optional[float] = 0.9,
        repetition_penalty: float = 1.12,
        stop_strings: tuple[str, ...] = ("\nUser:", "\nAssistant:"),
        cag_prefix_key: Optional[str] = None,
    ) -> str:
        if temperature < 0:
            raise ValueError("temperature must be non-negative")

        self.model.eval()
        max_ctx = int(self.model.config.context_length)
        eos_id = 2

        past_kv = None
        if cag_prefix_key and cag_prefix_key in self._cag_prefixes:
            prefix_ids, cached_kv = self._cag_prefixes[cag_prefix_key]
            suffix_ids = self.tokenizer.encode(prompt, add_bos=False)
            if not suffix_ids:
                suffix_ids = [1]
            if len(prefix_ids) + len(suffix_ids) < max_ctx - 8:
                # Reuse cached CAG prefix KV tensors without modifying the cache
                past_kv = [(k.clone(), v.clone()) for (k, v) in cached_kv]
                input_ids = prefix_ids + suffix_ids
                prefill_tensor = torch.tensor([suffix_ids], dtype=torch.long, device=self.device)
                logits, _, past_kv = self.model(prefill_tensor, past_key_values=past_kv, use_cache=True)
            else:
                past_kv = None

        if past_kv is None:
            input_ids = self.tokenizer.encode(prompt, add_bos=True)
            if not input_ids:
                input_ids = [1]
            if len(input_ids) >= max_ctx:
                input_ids = input_ids[-(max_ctx - 1):]
            prefill_tensor = torch.tensor([input_ids], dtype=torch.long, device=self.device)
            logits, _, past_kv = self.model(prefill_tensor, use_cache=True)

        generated_ids: list[int] = []
        recent_ids = list(input_ids)
        next_logits = logits[:, -1, :]

        for _ in range(max_new_tokens):
            next_id = self._sample_next_token(
                next_logits, recent_ids, temperature, top_k, top_p, repetition_penalty
            )
            tok = int(next_id.item())
            if tok == eos_id:
                break

            generated_ids.append(tok)
            recent_ids.append(tok)

            if stop_strings and len(generated_ids) >= 4:
                partial = self.tokenizer.decode(generated_ids, skip_special_tokens=True)
                for stop in stop_strings:
                    idx = partial.find(stop)
                    if idx != -1:
                        return partial[:idx]

            cur_len = past_kv[0][0].size(-2)
            if cur_len >= max_ctx:
                # Context full — stop cleanly rather than exceeding RoPE table
                break

            step_logits, _, past_kv = self.model(next_id, past_key_values=past_kv, use_cache=True)
            next_logits = step_logits[:, -1, :]

        text = self.tokenizer.decode(generated_ids, skip_special_tokens=True)
        for stop in stop_strings:
            idx = text.find(stop)
            if idx != -1:
                text = text[:idx]
        return text
