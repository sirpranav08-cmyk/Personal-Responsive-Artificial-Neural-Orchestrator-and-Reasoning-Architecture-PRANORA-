"""Unit tests for PRANAV-LLM Pro data, retrieval grounding, and syntax compilation."""
from __future__ import annotations

import json
import py_compile
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VERONICA_DIR = ROOT / "VERONICA"
PRANAV_DIR = ROOT / "PRANAV-LLM"

if str(VERONICA_DIR) not in sys.path:
    sys.path.insert(0, str(VERONICA_DIR))
if str(PRANAV_DIR) not in sys.path:
    sys.path.insert(0, str(PRANAV_DIR))

from core.pranav_cag_mag import CagMagEngine
from core.pranav_rag import LocalKnowledgeRetriever
from tokenizer.tokenizer import ByteBPE


class TestPranavProUpgrade(unittest.TestCase):
    def test_ultron_pro_datasets_valid_and_within_512_tokens(self):
        tok = ByteBPE.load(str(PRANAV_DIR / "tokenizer" / "pranav_tokenizer.json"))
        files = [
            PRANAV_DIR / "data" / "sft" / "ultron" / "train.jsonl",
            PRANAV_DIR / "data" / "sft" / "ultron_pro" / "train.jsonl",
            PRANAV_DIR / "data" / "sft" / "ultron_pro" / "validation.jsonl",
        ]
        total = 0
        max_len = 0
        context_count = 0
        for path in files:
            self.assertTrue(path.is_file(), f"Missing {path}")
            for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if not line.strip():
                    continue
                item = json.loads(line)
                user = item["user"].strip()
                assistant = item["assistant"].strip()
                ctx = (item.get("context") or "").strip()
                if ctx:
                    context_count += 1
                    prompt = f"Context: {ctx}\nUser: {user}\nAssistant:"
                else:
                    prompt = f"User: {user}\nAssistant:"
                ids = tok.encode(prompt, add_bos=True, add_eos=False) + tok.encode(" " + assistant, add_bos=False, add_eos=False) + [2]
                max_len = max(max_len, len(ids))
                self.assertLessEqual(len(ids), 512, f"{path}:{line_no} exceeds 512 tokens ({len(ids)})")
                total += 1
        self.assertGreaterEqual(total, 280)
        self.assertGreaterEqual(context_count, 10)
        self.assertLessEqual(max_len, 512)

    def test_local_rag_retriever_grounds_agi_and_skips_greetings(self):
        retriever = LocalKnowledgeRetriever(PRANAV_DIR)
        self.assertGreater(retriever.document_count, 250)

        agi_ctx = retriever.retrieve("tell me about agi")
        self.assertTrue(agi_ctx, "Expected AGI knowledge context")
        self.assertIn("Artificial General Intelligence", agi_ctx)

        rust_ctx = retriever.retrieve("Why use Rust instead of Python?")
        self.assertTrue(rust_ctx)
        self.assertIn("memory safety", rust_ctx.lower())

        self.assertEqual(retriever.retrieve("hello"), "")
        self.assertEqual(retriever.retrieve("who are you"), "")

    def test_cag_mag_engine_fuses_memory_episodic_history_and_cache(self):
        engine = CagMagEngine(PRANAV_DIR)
        engine.ingest_user_statement("my name is Pranav")
        engine.ingest_user_statement("remember that PRANORA uses hybrid TTS")
        engine.record_turn("What project am I building?", "You are building PRANORA.")

        # MAG long-term memory + CAG static knowledge on 512 context
        prompt, prefix_key = engine.build_prompt(
            "What is my name?",
            context_length=512,
            memories=[{"key": "user_role", "value": "Systems Architect", "pinned": True}],
        )
        self.assertIsNone(prefix_key)
        self.assertIn("Context:", prompt)
        self.assertIn("Pranav", prompt)

        # Unmatched general query triggers CAG KV-prefix routing when kv prefix tokens > 0
        engine.cag_kv_prefix_tokens = 32
        kv_prompt, kv_key = engine.build_prompt("compose a short tactical maxim about patience", context_length=512)
        self.assertEqual(kv_key, "ultron_core")
        self.assertTrue(kv_prompt.startswith("\nUser:"))

        # MAG write & deterministic recall
        ack = engine.resolve_mag_turn("my name is Pranav")
        self.assertIsNotNone(ack)
        self.assertIn("Pranav", ack)
        recalled = engine.resolve_mag_turn("What is my name?")
        self.assertEqual(recalled, "Your designation is Pranav.")

        # Direct greetings must stay clean and not inherit prior identical-turn Context
        engine.record_turn("hi", "Unavilable noise")
        hi_prompt, hi_key = engine.build_prompt("hi", context_length=512, history=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Listening."}])
        self.assertEqual(hi_prompt, "User: hi\nAssistant:")
        self.assertIsNone(hi_key)

        # CAG response caching and memory-version invalidation
        engine.cache_store("tell me about agi", "AGI performs cross-domain reasoning.")
        self.assertEqual(engine.cache_lookup("tell me about agi"), "AGI performs cross-domain reasoning.")
        engine.add_memory("new calibration factor", key="calib")
        self.assertIsNone(engine.cache_lookup("tell me about agi"))

    def test_all_upgraded_modules_compile(self):
        modules = [
            PRANAV_DIR / "model" / "layers.py",
            PRANAV_DIR / "model" / "pranav_llm.py",
            PRANAV_DIR / "model" / "tokenizer_bridge.py",
            PRANAV_DIR / "training" / "sft" / "dataset.py",
            PRANAV_DIR / "training" / "sft" / "train_pro.py",
            PRANAV_DIR / "training" / "sft" / "distill_ultron.py",
            VERONICA_DIR / "core" / "pranav_rag.py",
            VERONICA_DIR / "core" / "pranav_cag_mag.py",
            VERONICA_DIR / "core" / "pranav_adapter.py",
            VERONICA_DIR / "veronica" / "providers.py",
            VERONICA_DIR / "veronica" / "routes.py",
        ]
        for path in modules:
            py_compile.compile(str(path), doraise=True)


if __name__ == "__main__":
    unittest.main()
