from dataclasses import dataclass

@dataclass
class ModelConfig:
    vocab_size: int = 8000
    context_length: int = 256
    d_model: int = 256
    n_layers: int = 4
    n_heads: int = 4
    dropout: float = 0.0
    rope_base: float = 10000.0
    bias: bool = False

    def validate(self):
        assert self.d_model % self.n_heads == 0, "d_model must divide evenly by n_heads"
        assert (self.d_model // self.n_heads) % 2 == 0, "RoPE head dimension must be even"
        assert self.vocab_size > 0 and self.context_length > 0
        assert self.n_layers > 0 and self.n_heads > 0
