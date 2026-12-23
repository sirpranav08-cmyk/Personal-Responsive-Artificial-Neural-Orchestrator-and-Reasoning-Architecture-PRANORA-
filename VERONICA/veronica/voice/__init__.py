"""Speech services for VERONICA / PRANORA.

Preserves all existing STT (faster-whisper) and TTS (pyttsx3) interfaces while
adding the modular Hybrid TTS + ULTRON voice-processing architecture.
"""
from __future__ import annotations

from typing import Any

from .audio_processor import AudioProcessor
from .stt import SpeechError, stt_import_error, stt_status, transcribe
from .tts_router import TTSRoutingError
from .voice_config import VoiceConfigStore
from .voice_manager import VoiceManager, clean_for_speech as _clean_for_speech
from .voice_profiles import PROFILE_NAMES, get_profile, list_profiles

_manager: VoiceManager | None = None


def get_voice_manager() -> VoiceManager:
    global _manager
    if _manager is None:
        _manager = VoiceManager()
    return _manager


def tts_status(force: bool = False) -> dict[str, Any]:
    return get_voice_manager().tts_status(force=force)


async def synthesize(
    text: str,
    voice_id: str | None = None,
    rate: int | None = None,
    *,
    profile: str | None = None,
    provider: str | None = None,
    tts_mode: str | None = None,
    audio_processing: dict[str, Any] | None = None,
) -> tuple[bytes, dict[str, Any]]:
    try:
        return await get_voice_manager().synthesize(
            text,
            voice_id=voice_id,
            rate=rate,
            profile_name=profile,
            provider=provider,
            tts_mode=tts_mode,
            audio_processing=audio_processing,
        )
    except (ValueError, TTSRoutingError) as exc:
        raise SpeechError(str(exc)) from exc
    except Exception as exc:
        raise SpeechError(f"Speech synthesis failed: {exc}") from exc


def voice_status() -> dict[str, Any]:
    mgr = get_voice_manager()
    tts = mgr.tts_status()
    return {
        "stt": stt_status(),
        "tts": tts,
        "profile": tts.get("active_profile", "VERONICA"),
        "profiles": tts.get("profiles", []),
        "config": tts.get("config", {}),
        "providers": tts.get("providers", {}),
    }


__all__ = [
    "AudioProcessor",
    "PROFILE_NAMES",
    "SpeechError",
    "TTSRoutingError",
    "VoiceConfigStore",
    "VoiceManager",
    "_clean_for_speech",
    "get_profile",
    "get_voice_manager",
    "list_profiles",
    "stt_import_error",
    "stt_status",
    "synthesize",
    "transcribe",
    "tts_status",
    "voice_status",
]
