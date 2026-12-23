import torch
from torch import nn
import torch.nn.functional as F
from model.layers import RMSNorm, TransformerBlock


class PranavLLM(nn.Module):
    def __init__(self, config):
        super().__init__()
        config.validate()
        self.config = config
        self.token_embedding = nn.Embedding(config.vocab_size, config.d_model)
        self.blocks = nn.ModuleList(
            [TransformerBlock(config) for _ in range(config.n_layers)]
        )
        self.final_norm = RMSNorm(config.d_model)
        self.lm_head = nn.Linear(config.d_model, config.vocab_size, bias=False)
        self.lm_head.weight = self.token_embedding.weight
        self.apply(self._init_weights)

    @staticmethod
    def _init_weights(module):
        if isinstance(module, nn.Linear):
            nn.init.normal_(module.weight, mean=0.0, std=0.02)
            if module.bias is not None:
                nn.init.zeros_(module.bias)
        elif isinstance(module, nn.Embedding):
            nn.init.normal_(module.weight, mean=0.0, std=0.02)

    def forward(self, input_ids, targets=None, past_key_values=None, use_cache: bool = False):
        if input_ids.ndim != 2:
            raise ValueError("input_ids must have shape [batch, sequence]")
        past_len = past_key_values[0][0].size(-2) if past_key_values else 0
        if past_len + input_ids.size(1) > self.config.context_length:
            raise ValueError("Input exceeds configured context_length")
        x = self.token_embedding(input_ids)
        present_kv = [] if use_cache else None
        for idx, block in enumerate(self.blocks):
            layer_past = past_key_values[idx] if past_key_values is not None else None
            if use_cache:
                x, layer_present = block(x, past_kv=layer_past, use_cache=True)
                present_kv.append(layer_present)
            else:
                x = block(x)
        logits = self.lm_head(self.final_norm(x))
        loss = None
        if targets is not None:
            loss = F.cross_entropy(
                logits.reshape(-1, logits.size(-1)),
                targets.reshape(-1),
                ignore_index=-100,
            )
        if use_cache:
            return logits, loss, present_kv
        return logits, loss

    @torch.no_grad()
    def prefill_cache(self, input_ids):
        """Pre-encode a CAG prefix sequence into reusable per-layer KV tensors."""
        self.eval()
        _, _, past_kv = self.forward(input_ids, use_cache=True)
        return past_kv

    @torch.no_grad()
    def generate(self, input_ids, max_new_tokens=50, temperature=1.0, top_k=None):
        self.eval()
        for _ in range(max_new_tokens):
            idx = input_ids[:, -self.config.context_length:]
            logits, _ = self(idx)
            logits = logits[:, -1, :]
            if temperature <= 0:
                raise ValueError("temperature must be greater than zero")
            logits = logits / temperature
            if top_k is not None:
                k = min(int(top_k), logits.size(-1))
                cutoff = torch.topk(logits, k).values[:, -1, None]
                logits = logits.masked_fill(logits < cutoff, float("-inf"))
            probs = F.softmax(logits, dim=-1)
            next_id = torch.multinomial(probs, num_samples=1)
            input_ids = torch.cat((input_ids, next_id), dim=1)
        return input_ids
