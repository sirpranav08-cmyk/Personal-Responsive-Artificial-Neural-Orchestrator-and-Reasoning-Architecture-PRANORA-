"""Speech services for VERONICA.

Both directions are real implementations backed by locally installed engines.
Nothing is simulated: when an engine is missing the API reports unavailability
and the UI shows the reason.
"""
from __future__ import annotations

import asyncio
import os
import re
import tempfile
import threading
import time
from pathlib import Path

from . import config

_whisper_lock = threading.Lock()
_whisper_model = None
_whisper_state: dict = {
    "status": "not_loaded",
    "size": None,
    "error": None,
    "loaded_at": None,
    "load_seconds": None,
    "last_transcription": None,
}

_tts_lock = threading.Lock()
_tts_engine = None
_tts_state: dict = {"status": "unknown", "error": None, "voices": [], "languages": []}
_tts_checked_at = 0.0


class SpeechError(RuntimeError):
    pass


# ── speech to text ──────────────────────────────────────────────────────────

def stt_import_error() -> str | None:
    try:
        import faster_whisper  # noqa: F401
        return None
    except Exception as exc:
        return f"faster-whisper is not installed: {exc}"


def _load_whisper(size: str):
    global _whisper_model
    if _whisper_model is not None and _whisper_state.get("size") == size:
        return _whisper_model
    from faster_whisper import WhisperModel

    started = time.perf_counter()
    _whisper_state.update(status="loading", error=None)
    try:
        _whisper_model = WhisperModel(size, device="cpu", compute_type="int8")
        _whisper_state.update(
            status="ready",
            size=size,
            loaded_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
            load_seconds=round(time.perf_counter() - started, 2),
            error=None,
        )
        return _whisper_model
    except Exception as exc:
        _whisper_state.update(status="error", error=f"{type(exc).__name__}: {exc}")
        raise SpeechError(f"Whisper model could not be loaded: {exc}") from exc


def _transcribe_sync(path: str, size: str, language: str | None) -> dict:
    with _whisper_lock:
        model = _load_whisper(size)
    started = time.perf_counter()
    segments, info = model.transcribe(
        path,
        language=None if not language or language == "auto" else language,
        beam_size=1,
        vad_filter=True,
    )
    collected = []
    for segment in segments:
        text = (segment.text or "").strip()
        if text:
            collected.append(text)
    elapsed = time.perf_counter() - started
    result = {
        "text": " ".join(collected).strip(),
        "language": getattr(info, "language", None),
        "language_probability": round(float(getattr(info, "language_probability", 0.0) or 0), 3),
        "duration_seconds": round(float(getattr(info, "duration", 0.0) or 0), 2),
        "transcribe_seconds": round(elapsed, 2),
    }
    _whisper_state["last_transcription"] = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "language": result["language"],
        "seconds": result["transcribe_seconds"],
        "chars": len(result["text"]),
    }
    return result


async def transcribe(data: bytes, filename: str, language: str | None = None,
                     size: str | None = None) -> dict:
    problem = stt_import_error()
    if problem:
        raise SpeechError(problem)
    suffix = Path(filename or "audio.wav").suffix.lower() or ".wav"
    if suffix not in {".wav", ".webm", ".ogg", ".mp3", ".m4a", ".flac", ".mp4", ".aac"}:
        suffix = ".wav"
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix, dir=tempfile.gettempdir())
    try:
        tmp.write(data)
        tmp.close()
        return await asyncio.to_thread(
            _transcribe_sync, tmp.name, size or config.WHISPER_MODEL, language
        )
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


def stt_status() -> dict:
    return {
        "engine": "faster-whisper (local, CPU)",
        "available": stt_import_error() is None,
        "error": stt_import_error(),
        "default_model": config.WHISPER_MODEL,
        "status": _whisper_state["status"],
        "size": _whisper_state["size"],
        "load_seconds": _whisper_state["load_seconds"],
        "loaded_at": _whisper_state["loaded_at"],
        "last_error": _whisper_state["error"],
        "last_transcription": _whisper_state["last_transcription"],
        "languages": ["en", "ta", "auto"],
    }


# ── text to speech ──────────────────────────────────────────────────────────

def _init_tts_engine():
    global _tts_engine, _tts_checked_at
    if _tts_engine is not None:
        return _tts_engine
    import pyttsx3

    engine = pyttsx3.init()
    voices = []
    languages = set()
    for voice in engine.getProperty("voices") or []:
        languages_raw = voice.languages or []
        langs = []
        for lang in languages_raw:
            if isinstance(lang, bytes):
                langs.append(lang.decode("utf-8", "ignore"))
            else:
                langs.append(str(lang))
        for lang in langs:
            if lang:
                languages.add(lang.split("-")[0].lower())
        voices.append(
            {
                "id": voice.id,
                "name": voice.name,
                "languages": langs,
                "gender": getattr(voice, "gender", None),
            }
        )
    _tts_engine = engine
    _tts_checked_at = time.time()
    _tts_state.update(status="ready", error=None, voices=voices,
                      languages=sorted(languages))
    return _tts_engine


def tts_status(force: bool = False) -> dict:
    global _tts_checked_at
    if not force and _tts_engine is None and time.time() - _tts_checked_at < 5:
        pass
    else:
        if _tts_engine is None:
            try:
                with _tts_lock:
                    _init_tts_engine()
            except Exception as exc:
                _tts_state.update(status="error", error=f"{type(exc).__name__}: {exc}")
    return {
        "engine": "pyttsx3 / Windows SAPI5" if os.name == "nt" else "pyttsx3",
        "available": _tts_state["status"] == "ready",
        "status": _tts_state["status"],
        "error": _tts_state.get("error"),
        "voices": _tts_state.get("voices", []),
        "languages": _tts_state.get("languages", []),
        "tamil_voice_available": "ta" in (_tts_state.get("languages") or []),
    }


def _clean_for_speech(text: str) -> str:
    text = re.sub(r"```[\s\S]*?```", " code block omitted ", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_#>|]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:1200]


def _synthesize_sync(text: str, voice_id: str | None, rate: int | None) -> bytes:
    try:
        import pyttsx3
    except Exception as exc:
        raise SpeechError(f"pyttsx3 is not installed: {exc}") from exc

    out = tempfile.NamedTemporaryFile(delete=False, suffix=".wav", dir=tempfile.gettempdir())
    out.close()
    engine = pyttsx3.init()
    try:
        if rate:
            engine.setProperty("rate", int(rate))
        if voice_id:
            engine.setProperty("voice", voice_id)
        engine.save_to_file(text, out.name)
        engine.runAndWait()
    finally:
        try:
            engine.stop()
        except Exception:
            pass
    try:
        data = Path(out.name).read_bytes()
    finally:
        try:
            os.unlink(out.name)
        except OSError:
            pass
    if not data:
        raise SpeechError(
            "The speech engine produced no audio. No matching system voice may be installed."
        )
    return data


async def synthesize(text: str, voice_id: str | None = None,
                     rate: int | None = None) -> tuple[bytes, dict]:
    clean = _clean_for_speech(text)
    if not clean:
        raise SpeechError("There is no speakable text.")
    with _tts_lock:
        data = await asyncio.to_thread(_synthesize_sync, clean, voice_id, rate)
    return data, {"chars": len(clean), "voice": voice_id or "system default",
                  "rate": rate or config.TTS_RATE}


def voice_status() -> dict:
    return {"stt": stt_status(), "tts": tts_status()}
