"""Lightweight zero-dependency BM25/TF-IDF local knowledge retriever for PRANAV-LLM."""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

_TOKEN_RE = re.compile(r"[a-z0-9_+#]+")
_STOPWORDS = frozenset({
    "a", "about", "an", "and", "are", "as", "at", "be", "briefly", "by", "can", "compose", "could",
    "define", "describe", "do", "does", "explain", "for", "from", "give", "how",
    "i", "in", "into", "is", "it", "me", "my", "of", "on", "or", "please",
    "short", "shortly", "simply", "some", "summarize", "tell", "that", "the", "this", "to", "what",
    "when", "where", "which", "who", "why", "with", "would", "write", "you", "your",
})
_DIRECT_CHAT_PROMPTS = frozenset({
    "hello", "hi", "hey", "hey ultron", "good morning", "good night",
    "who are you", "what is your name", "how are you", "thank you", "thanks",
    "bye", "goodbye", "see you later", "ok", "okay", "yes", "no",
})


def _tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall((text or "").lower()) if len(t) >= 2 and t not in _STOPWORDS]


class LocalKnowledgeRetriever:
    """Indexes PRANAV-LLM local knowledge corpora for grounded context injection."""

    def __init__(self, pranav_root: Path):
        self.pranav_root = Path(pranav_root)
        self._docs: list[dict] = []
        self._idf: dict[str, float] = {}
        self._avg_len: float = 1.0
        self.build_index()

    @property
    def document_count(self) -> int:
        return len(self._docs)

    def build_index(self) -> None:
        raw_docs: list[tuple[str, str, float]] = []

        # Priority sources: Pro knowledge & ULTRON SFT first, then general English SFT and text corpora
        jsonl_sources = [
            (self.pranav_root / "data" / "sft" / "ultron_pro" / "train.jsonl", 1.35),
            (self.pranav_root / "data" / "sft" / "ultron" / "train.jsonl", 1.25),
            (self.pranav_root / "data" / "sft" / "en" / "train.jsonl", 1.0),
        ]
        for path, weight in jsonl_sources:
            if not path.is_file():
                continue
            for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except Exception:
                    continue
                user = str(item.get("user") or "").strip()
                assistant = str(item.get("assistant") or "").strip()
                ctx = str(item.get("context") or "").strip()
                if not user or not assistant:
                    continue
                search_text = f"{user} {ctx}".strip()
                snippet = ctx if len(ctx) >= 30 else assistant
                raw_docs.append((search_text, snippet, weight))

        data_dir = self.pranav_root / "data"
        if data_dir.is_dir():
            for txt_file in sorted(data_dir.glob("*.txt")):
                for para in txt_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                    clean = para.strip()
                    if len(clean) >= 30:
                        raw_docs.append((clean, clean, 0.95))

        df: Counter[str] = Counter()
        docs: list[dict] = []
        total_len = 0
        for search_text, snippet, weight in raw_docs:
            tokens = _tokenize(search_text)
            if not tokens:
                continue
            tf = Counter(tokens)
            for term in tf:
                df[term] += 1
            total_len += len(tokens)
            docs.append({
                "tf": tf,
                "len": len(tokens),
                "snippet": snippet,
                "weight": weight,
            })

        num_docs = max(1, len(docs))
        self._avg_len = max(1.0, total_len / num_docs)
        self._idf = {
            term: math.log(1.0 + (num_docs - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }
        self._docs = docs

    def retrieve(self, query: str, max_chars: int = 320, min_score: float = 1.6) -> str:
        norm = re.sub(r"[^a-z0-9\s]", "", (query or "").strip().lower()).strip()
        if not norm or norm in _DIRECT_CHAT_PROMPTS:
            return ""

        q_tokens = _tokenize(query)
        if not q_tokens or not self._docs:
            return ""

        k1 = 1.4
        b = 0.75
        best_score = 0.0
        best_snippet = ""
        min_matched = 2 if len(q_tokens) >= 3 else 1

        for doc in self._docs:
            score = 0.0
            matched = 0
            dl = doc["len"]
            tf_map = doc["tf"]
            for term in q_tokens:
                freq = tf_map.get(term, 0)
                if not freq:
                    continue
                matched += 1
                idf = self._idf.get(term, 0.0)
                denom = freq + k1 * (1.0 - b + b * (dl / self._avg_len))
                score += idf * ((freq * (k1 + 1.0)) / denom)
            if matched < min_matched:
                continue
            score *= doc["weight"]
            if score > best_score:
                best_score = score
                best_snippet = doc["snippet"]

        if best_score < min_score or not best_snippet:
            return ""
        if len(best_snippet) > max_chars:
            best_snippet = best_snippet[: max_chars - 3].rstrip() + "..."
        return best_snippet
