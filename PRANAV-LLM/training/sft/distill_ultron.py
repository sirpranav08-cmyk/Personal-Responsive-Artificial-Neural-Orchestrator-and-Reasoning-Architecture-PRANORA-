"""Optional synthetic ULTRON dataset distiller using Ollama or OpenRouter.

Generates new domain Q&A pairs (including Context-grounded RAG examples) into
PRANAV-LLM/data/sft/ultron_pro/distilled.jsonl so PRANAV-LLM Pro can be scaled
further using your local Ollama model or OpenRouter API key.
"""
from __future__ import annotations

import argparse
import json
import os
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT.parent / "VERONICA" / ".env"
OUT_FILE = ROOT / "data" / "sft" / "ultron_pro" / "train.jsonl"

DEFAULT_TOPICS = (
    "Artificial General Intelligence, agent planning, and alignment",
    "Transformer internals: attention, KV caching, quantization, LoRA",
    "Python concurrency, async/await, and FastAPI architecture",
    "Systems programming in Rust, memory safety, and ownership",
    "Cybersecurity: TLS, JWT, sandboxing, and privilege separation",
    "Physics, orbital mechanics, thermodynamics, and computing hardware",
)


def _read_env_key(name: str) -> str:
    if os.getenv(name):
        return os.environ[name].strip()
    if ENV_FILE.is_file():
        for line in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip().startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _ask_ollama(model: str, prompt: str) -> str:
    body = json.dumps({
        "model": model,
        "stream": False,
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8")
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return (data.get("message") or {}).get("content", "")


def _ask_openrouter(model: str, api_key: str, prompt: str) -> str:
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.4,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    choices = data.get("choices") or []
    return ((choices[0].get("message") or {}).get("content", "")) if choices else ""


def main() -> None:
    parser = argparse.ArgumentParser(description="Distill ULTRON training pairs via Ollama or OpenRouter.")
    parser.add_argument("--backend", choices=("auto", "ollama", "openrouter"), default="auto")
    parser.add_argument("--model", default="")
    parser.add_argument("--count", type=int, default=8, help="Examples per topic")
    args = parser.parse_args()

    api_key = _read_env_key("OPENROUTER_API_KEY")
    backend = args.backend
    if backend == "auto":
        backend = "openrouter" if api_key else "ollama"

    if backend == "openrouter" and not api_key:
        raise RuntimeError("OPENROUTER_API_KEY not found in environment or VERONICA/.env")

    existing_users: set[str] = set()
    if OUT_FILE.is_file():
        for line in OUT_FILE.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    existing_users.add(json.loads(line)["user"].strip().lower())
                except Exception:
                    pass

    added = 0
    for topic in DEFAULT_TOPICS:
        instruction = (
            f"Generate {args.count} distinct Q&A pairs about: {topic}.\n"
            "Voice of assistant: ULTRON — cold, concise, analytical, authoritative, zero fluff, 1-2 sentences max.\n"
            "Return ONLY a JSON array of objects with keys 'language' ('en'), 'user', 'assistant'."
        )
        raw = (
            _ask_openrouter(args.model or "openai/gpt-4o-mini", api_key, instruction)
            if backend == "openrouter"
            else _ask_ollama(args.model or "llama3.2", instruction)
        )
        start, end = raw.find("["), raw.rfind("]")
        if start < 0 or end <= start:
            continue
        items = json.loads(raw[start:end + 1])
        with OUT_FILE.open("a", encoding="utf-8") as fh:
            for item in items:
                user = str(item.get("user") or "").strip()
                assistant = str(item.get("assistant") or "").strip()
                if len(user) < 4 or len(assistant) < 10 or user.lower() in existing_users:
                    continue
                existing_users.add(user.lower())
                fh.write(json.dumps({"language": "en", "user": user, "assistant": assistant}, ensure_ascii=False) + "\n")
                added += 1
        print(f"Distilled topic '{topic}' (total added: {added})")

    print(f"Done. Added {added} new examples to {OUT_FILE}")


if __name__ == "__main__":
    main()
