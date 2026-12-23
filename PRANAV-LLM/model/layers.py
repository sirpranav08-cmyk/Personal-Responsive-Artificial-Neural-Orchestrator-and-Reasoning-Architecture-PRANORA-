import torch
from torch import nn
import torch.nn.functional as F


class RMSNorm(nn.Module):
    def __init__(self, dim: int, eps: float = 1e-6):
        super().__init__()
        self.eps = eps
        self.weight = nn.Parameter(torch.ones(dim))

    def forward(self, x):
        x32 = x.float()
        x_norm = x32 * torch.rsqrt(x32.pow(2).mean(dim=-1, keepdim=True) + self.eps)
        return (x_norm.to(dtype=x.dtype) * self.weight)


class RotaryEmbedding(nn.Module):
    def __init__(self, head_dim: int, max_seq_len: int, base: float = 10000.0):
        super().__init__()
        inv_freq = 1.0 / (base ** (torch.arange(0, head_dim, 2).float() / head_dim))
        positions = torch.arange(max_seq_len).float()
        freqs = torch.outer(positions, inv_freq)
        self.register_buffer("cos", freqs.cos(), persistent=False)
        self.register_buffer("sin", freqs.sin(), persistent=False)

    @staticmethod
    def _rotate_half(x):
        x1, x2 = x.chunk(2, dim=-1)
        return torch.cat((-x2, x1), dim=-1)

    def forward(self, q, k, offset: int = 0):
        seq_len = q.size(-2)
        cos = self.cos[offset:offset + seq_len]
        sin = self.sin[offset:offset + seq_len]
        cos = torch.cat((cos, cos), dim=-1)[None, None, :, :]
        sin = torch.cat((sin, sin), dim=-1)[None, None, :, :]
        return (q * cos + self._rotate_half(q) * sin,
                k * cos + self._rotate_half(k) * sin)


class CausalSelfAttention(nn.Module):
    def __init__(self, d_model, n_heads, context_length, dropout=0.0,
                 rope_base=10000.0, bias=False):
        super().__init__()
        assert d_model % n_heads == 0
        self.n_heads = n_heads
        self.head_dim = d_model // n_heads
        self.qkv = nn.Linear(d_model, 3 * d_model, bias=bias)
        self.out = nn.Linear(d_model, d_model, bias=bias)
        self.attn_dropout = dropout
        self.resid_dropout = nn.Dropout(dropout)
        self.rope = RotaryEmbedding(self.head_dim, context_length, rope_base)

    def forward(self, x, past_kv=None, use_cache: bool = False):
        batch, seq_len, d_model = x.shape
        qkv = self.qkv(x).view(batch, seq_len, 3, self.n_heads, self.head_dim)
        q, k, v = qkv.unbind(dim=2)
        q = q.transpose(1, 2)
        k = k.transpose(1, 2)
        v = v.transpose(1, 2)
        past_len = past_kv[0].size(-2) if past_kv is not None else 0
        q, k = self.rope(q, k, offset=past_len)
        if past_kv is not None:
            k = torch.cat((past_kv[0], k), dim=-2)
            v = torch.cat((past_kv[1], v), dim=-2)
            if seq_len == 1:
                y = F.scaled_dot_product_attention(
                    q, k, v,
                    attn_mask=None,
                    dropout_p=self.attn_dropout if self.training else 0.0,
                    is_causal=False,
                )
            else:
                past_mask = torch.ones((seq_len, past_len), dtype=torch.bool, device=q.device)
                suffix_mask = torch.tril(torch.ones((seq_len, seq_len), dtype=torch.bool, device=q.device))
                attn_mask = torch.cat((past_mask, suffix_mask), dim=-1)
                y = F.scaled_dot_product_attention(
                    q, k, v,
                    attn_mask=attn_mask,
                    dropout_p=self.attn_dropout if self.training else 0.0,
                    is_causal=False,
                )
        else:
            y = F.scaled_dot_product_attention(
                q, k, v,
                attn_mask=None,
                dropout_p=self.attn_dropout if self.training else 0.0,
                is_causal=True,
            )
        y = y.transpose(1, 2).contiguous().view(batch, seq_len, d_model)
        out = self.resid_dropout(self.out(y))
        if use_cache:
            return out, (k, v)
        return out


class SwiGLU(nn.Module):
    def __init__(self, d_model, dropout=0.0, bias=False):
        super().__init__()
        hidden = int((8 * d_model / 3 + 63) // 64 * 64)
        self.gate = nn.Linear(d_model, hidden, bias=bias)
        self.value = nn.Linear(d_model, hidden, bias=bias)
        self.down = nn.Linear(hidden, d_model, bias=bias)
        self.dropout = nn.Dropout(dropout)

    def forward(self, x):
        return self.dropout(self.down(F.silu(self.gate(x)) * self.value(x)))


class TransformerBlock(nn.Module):
    def __init__(self, config):
        super().__init__()
        self.norm1 = RMSNorm(config.d_model)
        self.attn = CausalSelfAttention(
            config.d_model, config.n_heads, config.context_length,
            config.dropout, config.rope_base, config.bias
        )
        self.norm2 = RMSNorm(config.d_model)
        self.mlp = SwiGLU(config.d_model, config.dropout, config.bias)

    def forward(self, x, past_kv=None, use_cache: bool = False):
        if use_cache:
            attn_out, present_kv = self.attn(self.norm1(x), past_kv=past_kv, use_cache=True)
            x = x + attn_out
            x = x + self.mlp(self.norm2(x))
            return x, present_kv
        x = x + self.attn(self.norm1(x))
        x = x + self.mlp(self.norm2(x))
        return x
