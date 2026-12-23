"""Existing VERONICA TTS engine provider (pyttsx3 / Windows SAPI5).

Preserves the exact original VERONICA voice behaviour and fallback compatibility.
"""
from __future__ import annotations

import os
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any

from .base_provider import BaseTTSProvider, TTSProviderError, TTSRequest, TTSResult


class VeronicaLegacyProvider(BaseTTSProvider):
    """Wraps the existing pyttsx3 / Windows SAPI5 engine unchanged."""

    name = "veronica"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._engine = None
        self._checked_at = 0.0
        self._state: dict[str, Any] = {
            "status": "unknown",
            "error": None,
            "voices": [],
            "languages": [],
        }

    def _init_engine(self):
        if self._engine is not None:
            return self._engine
        import pyttsx3

        engine = pyttsx3.init()
        voices: list[dict[str, Any]] = []
        languages: set[str] = set()
        for voice in engine.getProperty("voices") or []:
            languages_raw = voice.languages or []
            langs: list[str] = []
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
        self._engine = engine
        self._checked_at = time.time()
        self._state.update(
            status="ready",
            error=None,
            voices=voices,
            languages=sorted(languages),
        )
        return self._engine

    def is_available(self) -> bool:
        st = self.status()
        return bool(st.get("available"))

    def list_voices(self) -> list[dict[str, Any]]:
        return list(self.status().get("voices") or [])

    def status(self, force: bool = False) -> dict[str, Any]:
        if force or (self._engine is None and time.time() - self._checked_at >= 5):
            if self._engine is None:
                try:
                    with self._lock:
                        self._init_engine()
                except Exception as exc:
                    self._checked_at = time.time()
                    self._state.update(status="error", error=f"{type(exc).__name__}: {exc}")
        return {
            "provider": self.name,
            "engine": "pyttsx3 / Windows SAPI5" if os.name == "nt" else "pyttsx3",
            "available": self._state["status"] == "ready",
            "status": self._state["status"],
            "error": self._state.get("error"),
            "voices": list(self._state.get("voices", [])),
            "languages": list(self._state.get("languages", [])),
            "tamil_voice_available": "ta" in (self._state.get("languages") or []),
        }

    def _pick_voice_for_request(self, request: TTSRequest) -> tuple[str | None, str]:
        if request.voice_id:
            return request.voice_id, "unknown"
        if request.profile.prefer_male_voice:
            for v in self._state.get("voices", []):
                name_l = str(v.get("name") or "").lower()
                gender_l = str(v.get("gender") or "").lower()
                if "male" == gender_l or any(k in name_l for k in ("david", "mark", "george", "daniel", "male")):
                    return v["id"], "male"
        return None, "unknown"

    def synthesize(self, request: TTSRequest) -> TTSResult:
        try:
            import pyttsx3
        except Exception as exc:
            raise TTSProviderError(
                f"pyttsx3 is not installed: {exc}", retryable=False, reason="missing_dependency"
            ) from exc

        voice_id, gender = self._pick_voice_for_request(request)
        rate = request.rate
        if rate is None and request.profile.name == "ULTRON":
            rate = 152

        with self._lock:
            out = tempfile.NamedTemporaryFile(
                delete=False, suffix=".wav", dir=tempfile.gettempdir()
            )
            out.close()
            engine = pyttsx3.init()
            try:
                if rate:
                    engine.setProperty("rate", int(rate))
                if voice_id:
                    engine.setProperty("voice", voice_id)
                engine.save_to_file(request.text, out.name)
                engine.runAndWait()
            except Exception as exc:
                raise TTSProviderError(
                    f"pyttsx3 synthesis failed: {exc}", retryable=True, reason="synthesis_error"
                ) from exc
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
            raise TTSProviderError(
                "The speech engine produced no audio. No matching system voice may be installed.",
                retryable=True,
                reason="empty_audio",
            )

        sr = 22050
        try:
            with wave.open(Path(out.name) if False else __import__("io").BytesIO(data), "rb") as wf:
                sr = wf.getframerate()
        except Exception:
            pass

        return TTSResult(
            audio_bytes=data,
            provider=self.name,
            voice_name=voice_id or "system default",
            sample_rate=sr,
            voice_gender=gender,
            cached=False,
            metadata={"rate": rate},
        )
