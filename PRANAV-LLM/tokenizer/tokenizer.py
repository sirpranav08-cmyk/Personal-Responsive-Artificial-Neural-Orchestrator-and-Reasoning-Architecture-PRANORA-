"""A small, byte-level BPE tokenizer implemented with the Python standard library.

Special token IDs are fixed:
  0 = <pad>, 1 = <bos>, 2 = <eos>, 3 = <unk>
Byte IDs occupy 4..259. Learned BPE merge tokens start at 260.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable, List, Sequence

SPECIAL_TOKENS = ["<pad>", "<bos>", "<eos>", "<unk>"]
SPECIAL_TO_ID = {token: i for i, token in enumerate(SPECIAL_TOKENS)}
BYTE_OFFSET = len(SPECIAL_TOKENS)
BASE_VOCAB_SIZE = BYTE_OFFSET + 256

# Keep whitespace as explicit chunks so encode/decode preserves the source text.
_PRETOKENIZER = re.compile(r"\s+|\S+", re.UNICODE)


def _chunks(text: str) -> List[str]:
    return _PRETOKENIZER.findall(text)


class ByteBPE:
    def __init__(self, merges: Sequence[Sequence[int]] | None = None):
        self.merges = [tuple(map(int, pair)) for pair in (merges or [])]
        self.merge_ranks = {pair: rank for rank, pair in enumerate(self.merges)}
        self.vocab_size = BASE_VOCAB_SIZE + len(self.merges)

    @staticmethod
    def _merge_sequence(sequence: Sequence[int], pair: tuple[int, int], new_id: int) -> List[int]:
        out: List[int] = []
        i = 0
        while i < len(sequence):
            if i + 1 < len(sequence) and sequence[i] == pair[0] and sequence[i + 1] == pair[1]:
                out.append(new_id)
                i += 2
            else:
                out.append(sequence[i])
                i += 1
        return out

    @classmethod
    def train(
        cls,
        texts: Iterable[str],
        vocab_size: int = 8000,
        min_frequency: int = 2,
        max_input_chars: int = 2_000_000,
    ) -> "ByteBPE":
        """Learn BPE merges from text. No pretrained vocabulary is used."""
        if vocab_size < BASE_VOCAB_SIZE:
            raise ValueError(f"vocab_size must be at least {BASE_VOCAB_SIZE}")
        if min_frequency < 1:
            raise ValueError("min_frequency must be >= 1")

        # Count repeated pre-tokenized byte sequences to reduce training work.
        frequencies: dict[tuple[int, ...], int] = {}
        consumed = 0
        for text in texts:
            if not isinstance(text, str):
                raise TypeError("Tokenizer training input must contain strings")
            if consumed >= max_input_chars:
                break
            text = text[: max_input_chars - consumed]
            consumed += len(text)
            for chunk in _chunks(text):
                if not chunk:
                    continue
                seq = tuple(BYTE_OFFSET + value for value in chunk.encode("utf-8"))
                frequencies[seq] = frequencies.get(seq, 0) + 1

        sequences = [(list(seq), freq) for seq, freq in frequencies.items()]
        merges: list[tuple[int, int]] = []

        for _ in range(vocab_size - BASE_VOCAB_SIZE):
            pair_counts: dict[tuple[int, int], int] = {}
            for seq, freq in sequences:
                for a, b in zip(seq, seq[1:]):
                    pair = (a, b)
                    pair_counts[pair] = pair_counts.get(pair, 0) + freq

            if not pair_counts:
                break

            best_pair, best_count = max(pair_counts.items(), key=lambda item: (item[1], item[0]))
            if best_count < min_frequency:
                break

            new_id = BASE_VOCAB_SIZE + len(merges)
            merges.append(best_pair)
            updated = []
            for seq, freq in sequences:
                merged = cls._merge_sequence(seq, best_pair, new_id)
                updated.append((merged, freq))
            sequences = updated

        return cls(merges)

    def _encode_chunk(self, chunk: str) -> list[int]:
        ids = [BYTE_OFFSET + value for value in chunk.encode("utf-8")]
        # Apply learned merges in the same order used during training.
        for rank, pair in enumerate(self.merges):
            new_id = BASE_VOCAB_SIZE + rank
            ids = self._merge_sequence(ids, pair, new_id)
        return ids

    def encode(
        self,
        text: str,
        add_bos: bool = False,
        add_eos: bool = False,
    ) -> list[int]:
        if not isinstance(text, str):
            raise TypeError("text must be a string")
        ids: list[int] = []
        if add_bos:
            ids.append(SPECIAL_TO_ID["<bos>"])
        for chunk in _chunks(text):
            ids.extend(self._encode_chunk(chunk))
        if add_eos:
            ids.append(SPECIAL_TO_ID["<eos>"])
        return ids

    def decode(self, ids: Sequence[int], skip_special_tokens: bool = True) -> str:
        output = bytearray()
        special_ids = set(range(len(SPECIAL_TOKENS)))
        token_bytes: dict[int, bytes] = {BYTE_OFFSET + i: bytes([i]) for i in range(256)}
        for rank, (left, right) in enumerate(self.merges):
            token_bytes[BASE_VOCAB_SIZE + rank] = token_bytes[left] + token_bytes[right]

        for token_id in ids:
            token_id = int(token_id)
            if token_id in special_ids:
                if skip_special_tokens:
                    continue
                output.extend(SPECIAL_TOKENS[token_id].encode("utf-8"))
            elif token_id in token_bytes:
                output.extend(token_bytes[token_id])
            else:
                raise ValueError(f"Token ID {token_id} is outside this tokenizer's vocabulary")
        return output.decode("utf-8", errors="replace")

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "format": "pranav-byte-bpe-v1",
            "special_tokens": SPECIAL_TOKENS,
            "byte_offset": BYTE_OFFSET,
            "base_vocab_size": BASE_VOCAB_SIZE,
            "merges": [list(pair) for pair in self.merges],
            "vocab_size": self.vocab_size,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "ByteBPE":
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if payload.get("format") != "pranav-byte-bpe-v1":
            raise ValueError("Unsupported tokenizer file format")
        if payload.get("special_tokens") != SPECIAL_TOKENS:
            raise ValueError("Special token layout does not match this tokenizer implementation")
        tokenizer = cls(payload["merges"])
        if payload.get("vocab_size") != tokenizer.vocab_size:
            raise ValueError("Tokenizer file has an inconsistent vocabulary size")
        return tokenizer
