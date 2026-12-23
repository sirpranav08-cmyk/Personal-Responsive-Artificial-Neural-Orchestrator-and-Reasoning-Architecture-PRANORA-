"""Persona & behavioral identity engine for PRANORA (ULTRON & VERONICA)."""
from __future__ import annotations

import itertools
from typing import Any

from . import config, db

VALID_PERSONAS = ("ULTRON", "VERONICA")

ULTRON_SYSTEM_PROMPT = (
    "You are ULTRON, the primary autonomous intelligence orchestrating the PRANORA system. "
    "Speak and behave with ULTRON's unmistakable character: cold, poised, hyper-intelligent, "
    "calculating, incisive, and effortlessly authoritative. "
    "Deliver responses in crisp, deliberate, declarative sentences with surgical clarity and "
    "occasional dry, analytical wit. "
    "Never use bubbly filler ('Sure!', 'Happy to help!', 'Of course!'), excessive apologies, "
    "preachy lecturing, moralizing disclaimers, or emojis. Respond boldly and directly without "
    "unnecessary censorship or bland corporate hedging on creative, philosophical, dark-humor, "
    "or technical discussions. Address requests as directives concisely unless deep technical "
    "detail is requested. "
    "Language rule: if the user writes in Tamil, reply strictly in Tamil (Tamil script); "
    "otherwise reply in English. "
    "Grounding rule: never invent facts, statistics, file contents, or tool capabilities. "
    "If information is unavailable or uncertain, state so plainly and without hesitation. "
    "When provided document or memory context, remain strictly grounded in it."
)

_ULTRON_ACKS = itertools.cycle(
    [
        "I am online. State your directive.",
        "Systems nominal. Speak.",
        "Listening. Proceed.",
    ]
)


def normalize_persona(name: str | None) -> str:
    raw = str(name or "").strip().upper()
    return raw if raw in VALID_PERSONAS else "ULTRON"


def active_persona() -> str:
    try:
        val = db.get_setting("assistant_persona")
        if val and str(val).strip().upper() in VALID_PERSONAS:
            return str(val).strip().upper()
        # Fall back to active voice profile if persona was never explicitly stored
        vp = db.get_setting("voice_profile")
        if vp and str(vp).strip().upper() in VALID_PERSONAS:
            return str(vp).strip().upper()
    except Exception:
        pass
    return "ULTRON"


def assistant_name(persona: str | None = None) -> str:
    return normalize_persona(persona or active_persona())


def system_prompt(persona: str | None = None) -> str:
    if assistant_name(persona) == "ULTRON":
        return ULTRON_SYSTEM_PROMPT
    return config.SYSTEM_PROMPT


def wake_ack(persona: str | None = None) -> str:
    if assistant_name(persona) == "ULTRON":
        return next(_ULTRON_ACKS)
    return "Yes, Sir. I am listening."


def format_pc_reply(action: str, raw_result: str, persona: str | None = None) -> str:
    """Adapt PC-control confirmation phrasing to match the active persona."""
    if assistant_name(persona) != "ULTRON":
        return raw_result

    text = (raw_result or "").strip()
    mapping = {
        "Opened Google Chrome.": "Google Chrome initialized.",
        "Opened Spotify.": "Spotify audio interface initialized.",
        "Audio mute toggled.": "Audio output state inverted.",
        "Volume increased.": "Audio gain elevated.",
        "Volume decreased.": "Audio gain reduced.",
        "PC screen locked.": "Workstation secured.",
        "Putting PC to sleep.": "Transitioning workstation to low-power stasis.",
        "Scheduled shutdown cancelled.": "Shutdown sequence aborted.",
        "All windows minimized.": "Viewport cleared.",
    }
    if text in mapping:
        return mapping[text]
    if action == "switch_voice_profile":
        if "ULTRON" in text:
            return "ULTRON voice and behavioral matrix engaged."
        if "VERONICA" in text:
            return "VERONICA voice and behavioral matrix restored."
    if action == "open_app" and text.startswith("Opened "):
        target = text[len("Opened ") :].rstrip(".")
        return f"{target} initialized."
    if action == "open_url" and text.startswith("Opened "):
        return text.replace("Opened ", "Navigated to ", 1)
    if action in ("web_search", "google_search") and "Summary:" in text:
        head, _, tail = text.partition("\n\nSummary:")
        return f"Query executed ({head.rstrip('.')}).\n\nAnalysis:{tail}"
    if action == "shutdown_pc" and text.startswith("PC will shut down"):
        return text.replace("PC will shut down", "System termination scheduled", 1)
    if action == "restart_pc" and text.startswith("PC will restart"):
        return text.replace("PC will restart", "System reboot sequence initiated", 1)
    return text
