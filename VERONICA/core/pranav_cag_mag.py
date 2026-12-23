"""CAG (Cache-Augmented Generation) + MAG (Memory-Augmented Generation) for PRANAV-LLM."""
from __future__ import annotations

import hashlib
import re
from collections import OrderedDict, deque
from pathlib import Path
from typing import Any

from core.pranav_rag import LocalKnowledgeRetriever, _DIRECT_CHAT_PROMPTS, _tokenize

CORE_CAG_PREFIX_TEXT = (
    "Context: ULTRON orchestrates PRANORA via the VERONICA backend, "
    "PRANAV-LLM Pro transformer, always-on wake word, hybrid TTS voice, "
    "and Windows PC control."
)

_MEMORY_PATTERNS = (
    ("fact", re.compile(r"^\s*remember\s+(?:that\s+)?(.+)$", re.IGNORECASE)),
    ("user_name", re.compile(r"^\s*(?:my name is|call me)\s+([a-z0-9 _.-]{2,40})[.!?]*$", re.IGNORECASE)),
    ("user_location", re.compile(r"^\s*(?:i live in|i am from|i'm from)\s+([a-z0-9 ,._'-]{2,60})[.!?]*$", re.IGNORECASE)),
    ("user_role", re.compile(r"^\s*(?:i work as|i am a|i'm a)\s+([a-z0-9 ,._'-]{2,60})[.!?]*$", re.IGNORECASE)),
)


class CagMagEngine:
    """Fuses CAG (KV prefix + response + static knowledge cache) with MAG (episodic + long-term memory)."""

    def __init__(self, pranav_root: Path, max_response_cache: int = 128, max_episodic: int = 8) -> None:
        self.pranav_root = Path(pranav_root)
        self.knowledge = LocalKnowledgeRetriever(self.pranav_root)
        self._response_cache: OrderedDict[str, str] = OrderedDict()
        self._max_response_cache = max_response_cache
        self._episodic: deque[tuple[str, str]] = deque(maxlen=max_episodic)
        self._local_memories: list[dict[str, str]] = []
        self._memory_version = 1
        self.cag_kv_prefix_tokens = 0
        self.stats: dict[str, int] = {
            "cag_response_hits": 0,
            "cag_kv_prefix_uses": 0,
            "cag_knowledge_hits": 0,
            "mag_memory_hits": 0,
            "mag_episodic_hits": 0,
        }

    def init_kv_prefix(self, generator: Any) -> int:
        """Pre-compute KV cache for CORE_CAG_PREFIX_TEXT once at model load."""
        if generator is None or not hasattr(generator, "build_cag_prefix"):
            return 0
        try:
            self.cag_kv_prefix_tokens = int(generator.build_cag_prefix(CORE_CAG_PREFIX_TEXT, cache_key="ultron_core"))
        except Exception:
            self.cag_kv_prefix_tokens = 0
        return self.cag_kv_prefix_tokens

    def add_memory(self, value: str, key: str | None = None, kind: str = "fact") -> None:
        clean = (value or "").strip()
        if not clean:
            return
        if key:
            for item in self._local_memories:
                if item.get("key") == key:
                    if item.get("value") == clean:
                        return
                    item["value"] = clean
                    self._bump_memory_version()
                    return
        self._local_memories.append({"kind": kind, "key": key or "", "value": clean})
        self._bump_memory_version()

    def record_turn(self, user_text: str, assistant_text: str) -> None:
        u = (user_text or "").strip()
        a = (assistant_text or "").strip()
        if u and a:
            self._episodic.append((u, a))
            self._bump_memory_version()

    def _bump_memory_version(self) -> None:
        self._memory_version += 1

    def ingest_user_statement(self, query: str) -> tuple[str, str] | None:
        """Capture explicit user facts into standalone MAG memory when applicable."""
        q = (query or "").strip()
        if not q or "?" in q:
            return None
        for key_name, pat in _MEMORY_PATTERNS:
            m = pat.match(q)
            if m:
                fact = m.group(1).strip().rstrip(".")
                if len(fact) >= 2:
                    self.add_memory(fact, key=key_name if key_name != "fact" else None, kind="user_fact")
                    return (key_name, fact)
        return None

    def resolve_mag_turn(
        self,
        query: str,
        memories: list[dict] | None = None,
        history: list[dict] | None = None,
    ) -> str | None:
        """Handle explicit MAG memory write/recall deterministically without hallucination."""
        q = (query or "").strip()
        if not q:
            return None

        captured = self.ingest_user_statement(q)
        if captured is not None:
            key_name, fact = captured
            if key_name == "user_name":
                return f"Designation recorded: {fact}. I will retain this in memory."
            if key_name == "user_location":
                return f"Location logged in memory: {fact}."
            if key_name == "user_role":
                return f"Profile updated: {fact}."
            return f"Stored in memory: {fact}."

        norm = re.sub(r"[^a-z0-9\s]", "", q.lower()).strip()
        combined = list(self._local_memories) + list(memories or [])

        # Check explicit name / identity recall
        if re.search(r"\b(what is my name|whats my name|who am i|do you know my name|tell me my name)\b", norm):
            for mem in reversed(combined):
                if mem.get("key") == "user_name" and str(mem.get("value") or "").strip():
                    return f"Your designation is {str(mem['value']).strip()}."
            # Check recent user history fallback ("my name is X")
            for msg in reversed(history or []):
                if msg.get("role") == "user":
                    m = _MEMORY_PATTERNS[1][1].match(str(msg.get("content") or ""))
                    if m:
                        return f"Your designation is {m.group(1).strip()}."
            return "No name is stored in memory yet. Tell me 'my name is ...' to record it."

        # Check location recall
        if re.search(r"\b(where do i live|where am i from|what is my location)\b", norm):
            for mem in reversed(combined):
                if mem.get("key") == "user_location" and str(mem.get("value") or "").strip():
                    return f"Your recorded location is {str(mem['value']).strip()}."

        # Check role recall
        if re.search(r"\b(what is my role|what do i work as|what is my job)\b", norm):
            for mem in reversed(combined):
                if mem.get("key") == "user_role" and str(mem.get("value") or "").strip():
                    return f"Your recorded role is {str(mem['value']).strip()}."

        # Check explicit "what do you remember / what did i tell you"
        if re.search(r"\b(what do you remember|what did i tell you|show my memory|list memories)\b", norm):
            vals = [str(m.get("value") or "").strip() for m in combined if str(m.get("value") or "").strip()]
            if vals:
                unique = list(dict.fromkeys(vals))[-4:]
                return "Active memory records: " + "; ".join(unique) + "."
            return "Memory store is currently empty."

        return None

    @staticmethod
    def _memory_fingerprint(memories: list[dict] | None, history: list[dict] | None) -> str:
        mem_sig = "|".join(f"{m.get('key', '')}:{m.get('value', '')}" for m in (memories or [])[:8])
        hist_sig = "|".join(f"{h.get('role', '')}:{h.get('content', '')}" for h in (history or [])[-4:])
        return hashlib.sha1(f"{mem_sig}::{hist_sig}".encode("utf-8")).hexdigest()[:12]

    def cache_lookup(
        self,
        query: str,
        memories: list[dict] | None = None,
        history: list[dict] | None = None,
    ) -> str | None:
        norm = re.sub(r"\s+", " ", (query or "").strip().lower())
        if not norm:
            return None
        fp = self._memory_fingerprint(memories, history)
        cache_key = f"{self._memory_version}:{fp}:{norm}"
        hit = self._response_cache.get(cache_key)
        if hit is not None:
            self._response_cache.move_to_end(cache_key)
            self.stats["cag_response_hits"] += 1
            return hit
        return None

    def cache_store(
        self,
        query: str,
        answer: str,
        memories: list[dict] | None = None,
        history: list[dict] | None = None,
    ) -> None:
        norm = re.sub(r"\s+", " ", (query or "").strip().lower())
        clean_ans = (answer or "").strip()
        if not norm or not clean_ans:
            return
        fp = self._memory_fingerprint(memories, history)
        cache_key = f"{self._memory_version}:{fp}:{norm}"
        self._response_cache[cache_key] = clean_ans
        self._response_cache.move_to_end(cache_key)
        while len(self._response_cache) > self._max_response_cache:
            self._response_cache.popitem(last=False)

    def _retrieve_mag_memory(
        self,
        query: str,
        external_memories: list[dict] | None = None,
        history: list[dict] | None = None,
    ) -> str:
        q_tokens = set(_tokenize(query))
        combined_memories: list[dict] = list(external_memories or []) + list(self._local_memories)

        scored_mems: list[tuple[float, str]] = []
        seen_mem_text: set[str] = set()
        for mem in combined_memories:
            val = str(mem.get("value") or "").strip()
            key = str(mem.get("key") or "").strip()
            if not val:
                continue
            m_tokens = set(_tokenize(f"{key.replace('_', ' ')} {val}"))
            overlap = len(q_tokens & m_tokens)
            pinned_hit = bool(mem.get("pinned")) and any(w in query.lower() for w in ("name", "who am i", "remember", "preference", "role"))
            score = overlap * 2.0 + (0.5 if pinned_hit else 0.0)
            if score > 0:
                formatted = f"{key}: {val}" if key else val
                if formatted not in seen_mem_text:
                    seen_mem_text.add(formatted)
                    scored_mems.append((score, formatted))
        scored_mems.sort(key=lambda item: item[0], reverse=True)
        top_mems = [text for _, text in scored_mems[:2]]

        # Check recent episodic conversation memory (external messages or local deque)
        episodic_pairs: list[tuple[str, str]] = list(self._episodic)
        if history:
            recent_user = ""
            for msg in history[-6:]:
                role = msg.get("role")
                content = str(msg.get("content") or "").strip()
                if role == "user" and content != query.strip():
                    recent_user = content
                elif role == "assistant" and recent_user and content:
                    episodic_pairs.append((recent_user, content))
                    recent_user = ""

        best_ep = ""
        best_ep_score = 0
        q_clean = re.sub(r"\s+", " ", query.strip().lower())
        for u, a in reversed(episodic_pairs):
            if re.sub(r"\s+", " ", u.strip().lower()) == q_clean:
                continue
            ep_tokens = set(_tokenize(f"{u} {a}"))
            overlap = len(q_tokens & ep_tokens)
            if overlap > best_ep_score and overlap >= 2:
                best_ep_score = overlap
                best_ep = f"Previous turn — User: {u[:80]} | Assistant: {a[:120]}"

        parts: list[str] = []
        if top_mems:
            self.stats["mag_memory_hits"] += 1
            parts.append("Memory: " + "; ".join(top_mems))
        if best_ep and best_ep_score > 0:
            self.stats["mag_episodic_hits"] += 1
            parts.append(best_ep)
        return " | ".join(parts)

    def build_prompt(
        self,
        query: str,
        *,
        context_length: int,
        memories: list[dict] | None = None,
        history: list[dict] | None = None,
        allow_context_block: bool = True,
    ) -> tuple[str, str | None]:
        """Build prompt and optional CAG KV prefix key for PranavTextGenerator."""
        user_text = (query or "").strip()
        if user_text.startswith("User:") and user_text.endswith("Assistant:"):
            return user_text, None

        norm = re.sub(r"[^a-z0-9\s]", "", user_text.lower()).strip()

        # Keep direct greetings and short conversational turns clean (no RAG/episodic Context pollution)
        if norm in _DIRECT_CHAT_PROMPTS:
            return f"User: {user_text}\nAssistant:", None

        # On 512+ context checkpoints (PRANAV-LLM Pro), fuse MAG memories + CAG knowledge into Context:
        if allow_context_block and context_length >= 512:
            mag_ctx = self._retrieve_mag_memory(user_text, external_memories=memories, history=history)
            cag_ctx = self.knowledge.retrieve(user_text, max_chars=260)
            if cag_ctx:
                self.stats["cag_knowledge_hits"] += 1

            fused = " | ".join(p for p in (mag_ctx, cag_ctx) if p)
            if len(fused) > 320:
                fused = fused[:317].rstrip() + "..."
            if fused:
                return f"Context: {fused}\nUser: {user_text}\nAssistant:", None

            # Use pre-cached CAG KV prefix for general/system queries without specific RAG match
            if self.cag_kv_prefix_tokens > 0 and norm not in _DIRECT_CHAT_PROMPTS:
                self.stats["cag_kv_prefix_uses"] += 1
                return f"\nUser: {user_text}\nAssistant:", "ultron_core"

        return f"User: {user_text}\nAssistant:", None

    def get_stats(self) -> dict[str, Any]:
        return {
            "mode": "CAG+MAG",
            "cag_cached_documents": self.knowledge.document_count,
            "cag_kv_prefix_tokens": self.cag_kv_prefix_tokens,
            "cag_response_cache_entries": len(self._response_cache),
            "mag_episodic_turns": len(self._episodic),
            "mag_local_memories": len(self._local_memories),
            **self.stats,
        }
