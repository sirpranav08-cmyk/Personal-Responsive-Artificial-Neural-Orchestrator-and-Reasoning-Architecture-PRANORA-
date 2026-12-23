"""Speech-to-text (faster-whisper) service preserved unchanged for VERONICA."""
from __future__ import annotations

import asyncio
import os
import tempfile
import threading
import time
from pathlib import Path

from .. import config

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


class SpeechError(RuntimeError):
    pass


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


async def transcribe(
    data: bytes, filename: str, language: str | None = None, size: str | None = None
) -> dict:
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
