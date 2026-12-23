"""Environment-driven configuration for the unified VERONICA server.

No secrets are stored in this file. All provider credentials are read from
the environment (or a local ``.env`` file that is never served to the client).
"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]          # PRANORA/VERONICA
PROJECT_DIR = BASE_DIR.parent                            # PRANORA
PRANAV_DIR = PROJECT_DIR / "PRANAV-LLM"
LEGACY_UI_DIR = BASE_DIR / "ui" / "src"
UI_DIR = BASE_DIR / "ui"


def _apply_env_file(path: Path, *, override: bool = False) -> None:
    """Populate os.environ from a .env file."""
    if not path.is_file():
        return
    try:
        for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            cleaned = value.strip().strip('"').strip("'")
            if not key or not cleaned:
                continue
            if not override and key in os.environ:
                continue
            os.environ[key] = cleaned
    except OSError:
        pass


def reload_env() -> None:
    """Load or refresh environment variables from .env files."""
    for candidate in (PROJECT_DIR / ".env", BASE_DIR / ".env"):
        _apply_env_file(candidate, override=(candidate == BASE_DIR / ".env"))


reload_env()


def _path_env(name: str, default: Path) -> Path:
    raw = os.getenv(name)
    return Path(raw) if raw else default


HOST = os.getenv("VERONICA_HOST", "127.0.0.1")
PORT = int(os.getenv("VERONICA_PORT", "8765"))

DATA_DIR = _path_env("VERONICA_DATA_DIR", BASE_DIR / "agent" / "data")
DB_PATH = DATA_DIR / "veronica.db"
DOCUMENTS_DIR = DATA_DIR / "documents"
LOGS_DIR = DATA_DIR / "logs"
LOG_FILE = LOGS_DIR / "veronica.log"

# Legacy data files are *imported* (read-only) on first start.
LEGACY_MEMORY_FILE = DATA_DIR / "memory.json"
LEGACY_FACTS_FILE = DATA_DIR / "facts.json"
LEGACY_REMINDERS_FILE = DATA_DIR / "reminders.json"

OLLAMA_URL = (
    os.getenv("VERONICA_OLLAMA_URL")
    or os.getenv("OLLAMA_HOST")
    or "http://127.0.0.1:11434"
).rstrip("/")


def _normalise_ollama_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return "http://127.0.0.1:11434"
    if not raw.startswith(("http://", "https://")):
        raw = "http://" + raw
    if raw.endswith("/api"):
        raw = raw[:-4]
    raw = raw.rstrip("/")
    # 0.0.0.0 is a server bind address, not a valid Windows client target
    raw = raw.replace("://0.0.0.0", "://127.0.0.1").replace("://[::]", "://127.0.0.1")
    scheme, _, rest = raw.partition("://")
    if "/" not in rest and ":" not in rest:
        raw = f"{scheme}://{rest}:11434"
    return raw


OLLAMA_URL = _normalise_ollama_url(OLLAMA_URL)

DEFAULT_MODEL = os.getenv("VERONICA_MODEL", "llama3.2")
DEFAULT_PROVIDER = os.getenv("VERONICA_PROVIDER", "ollama")

MAX_UPLOAD_MB = int(os.getenv("VERONICA_MAX_UPLOAD_MB", "25"))
CONTEXT_MESSAGES = int(os.getenv("VERONICA_CONTEXT_MESSAGES", "12"))

WHISPER_MODEL = os.getenv("VERONICA_WHISPER_MODEL", "tiny")
TTS_RATE = int(os.getenv("VERONICA_TTS_RATE", "175"))

APP_NAME = "VERONICA"
APP_ECOSYSTEM = "PRANORA"
APP_TAGLINE = "Dream \u2022 Learn \u2022 Assist \u2022 Evolve"

SYSTEM_PROMPT = (
    "You are VERONICA, a personal AI assistant in the PRANORA ecosystem. "
    "You are helpful, precise and concise. The user may write in English or Tamil. "
    "Always answer in the same language the user wrote in: reply in Tamil (Tamil script) "
    "when the user writes in Tamil, otherwise reply in English. "
    "Never claim to be a model or product you are not. Do not invent facts, "
    "statistics or capabilities. If information is unavailable, say so plainly. "
    "When you use provided document context, stay grounded in it."
)


def ensure_directories() -> None:
    for directory in (DATA_DIR, DOCUMENTS_DIR, LOGS_DIR):
        directory.mkdir(parents=True, exist_ok=True)
