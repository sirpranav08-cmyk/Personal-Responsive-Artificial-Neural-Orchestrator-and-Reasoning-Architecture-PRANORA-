"""Central voice orchestrator for PRANORA / VERONICA."""
from __future__ import annotations

import asyncio
import re
import threading
from typing import Any

from .. import config
from .audio_processor import AudioProcessor
from .providers import (
    CloudNeuralProvider,
    OfflineNeuralProvider,
    TTSRequest,
    VeronicaLegacyProvider,
)
from .tts_router import TTSRouter, TTSRoutingError
from .voice_config import VoiceConfigStore, validate_audio_processing
from .voice_profiles import get_profile, list_profiles, normalize_profile_name


def clean_for_speech(text: str) -> str:
    """Strip markdown/code noise while keeping punctuation for natural/ULTRON pacing."""
    text = re.sub(r"```[\s\S]*?```", " code block omitted ", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_#>|]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:1200]


class VoiceManager:
    """High-level interface managing profiles, hybrid routing, and DSP processing."""

    def __init__(
        self,
        config_store: VoiceConfigStore | None = None,
        audio_processor: AudioProcessor | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self.config_store = config_store or VoiceConfigStore()
        self.audio_processor = audio_processor or AudioProcessor()
        self.veronica_provider = VeronicaLegacyProvider()
        self.offline_provider = OfflineNeuralProvider()
        self.cloud_provider = CloudNeuralProvider()
        self.providers = {
            "offline": self.offline_provider,
            "cloud": self.cloud_provider,
            "veronica": self.veronica_provider,
        }
        self.router = TTSRouter(self.providers)

    def get_config(self) -> dict[str, Any]:
        return self.config_store.load()

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        cfg = self.config_store.update(patch)
        self.cloud_provider.cloud_backend = cfg.get("cloud_provider", "elevenlabs")
        return cfg

    def set_profile(self, profile_name: str) -> dict[str, Any]:
        name = normalize_profile_name(profile_name)
        return self.update_config({"active_profile": name})

    def list_profiles(self) -> list[dict[str, Any]]:
        return list_profiles()

    def provider_statuses(self, force_legacy: bool = False) -> dict[str, dict[str, Any]]:
        return {
            "offline": self.offline_provider.status(),
            "cloud": self.cloud_provider.status(),
            "veronica": self.veronica_provider.status(force=force_legacy),
        }

    def tts_status(self, force: bool = False) -> dict[str, Any]:
        """Backward-compatible status payload extended with profile and hybrid provider details."""
        cfg = self.get_config()
        statuses = self.provider_statuses(force_legacy=force)
        legacy = statuses["veronica"]
        offline = statuses["offline"]
        cloud = statuses["cloud"]
        any_available = bool(legacy["available"] or offline["available"] or cloud["available"])

        active_profile = cfg["active_profile"]
        if active_profile == "VERONICA":
            engine_label = legacy["engine"]
        else:
            mode = cfg["tts_mode"]
            pref = cfg["preferred_provider"]
            engine_label = f"Hybrid TTS ({active_profile} · {mode}/{pref})"

        error_msg = None if any_available else (
            legacy.get("error") or offline.get("error") or cloud.get("error")
        )

        return {
            "engine": engine_label,
            "available": any_available,
            "status": "ready" if any_available else "error",
            "error": error_msg,
            "voices": legacy.get("voices", []),
            "languages": legacy.get("languages", []),
            "tamil_voice_available": legacy.get("tamil_voice_available", False),
            # Extended fields for PRANORA hybrid voice architecture
            "active_profile": active_profile,
            "tts_mode": cfg["tts_mode"],
            "preferred_provider": cfg["preferred_provider"],
            "cloud_provider": cfg["cloud_provider"],
            "providers": statuses,
            "profiles": self.list_profiles(),
            "config": cfg,
        }

    def _resolve_effective_dsp(
        self,
        cfg: dict[str, Any],
        profile_name: str,
        override: dict[str, Any] | None,
    ) -> dict[str, Any]:
        profile = get_profile(profile_name)
        if profile_name == cfg.get("active_profile"):
            base = dict(cfg.get("audio_processing") or profile.audio_processing.to_dict())
        else:
            base = profile.audio_processing.to_dict()
        if override:
            return validate_audio_processing(override, base)
        return base

    def synthesize_sync(
        self,
        text: str,
        *,
        voice_id: str | None = None,
        rate: int | None = None,
        profile_name: str | None = None,
        provider: str | None = None,
        tts_mode: str | None = None,
        audio_processing: dict[str, Any] | None = None,
        use_cache: bool | None = None,
    ) -> tuple[bytes, dict[str, Any]]:
        clean = clean_for_speech(text)
        if not clean:
            raise ValueError("There is no speakable text.")

        cfg = self.get_config()
        resolved_profile_name = normalize_profile_name(profile_name or cfg["active_profile"])
        profile = get_profile(resolved_profile_name)

        effective_mode = (tts_mode or cfg.get("tts_mode") or "hybrid").strip().lower()
        effective_pref = (cfg.get("preferred_provider") or "offline").strip().lower()
        self.cloud_provider.cloud_backend = cfg.get("cloud_provider", "elevenlabs")

        offline_models = cfg.get("offline_models") or {}
        preferred_offline_model = offline_models.get(resolved_profile_name)

        request = TTSRequest(
            text=clean,
            profile=profile,
            voice_id=voice_id,
            rate=rate,
            preferred_model=preferred_offline_model,
            use_cache=cfg.get("cache_enabled", True) if use_cache is None else use_cache,
        )

        decision = self.router.synthesize(
            request,
            tts_mode=effective_mode,
            preferred_provider=effective_pref,
            cloud_fallback_enabled=bool(cfg.get("cloud_fallback_enabled", True)),
            offline_fallback_enabled=bool(cfg.get("offline_fallback_enabled", True)),
            provider_override=provider,
        )

        dsp_cfg = self._resolve_effective_dsp(cfg, resolved_profile_name, audio_processing)
        # If VERONICA profile is selected and no custom override enabled DSP, keep exact raw SAPI5 output
        if resolved_profile_name == "VERONICA" and not dsp_cfg.get("enabled", False):
            final_wav = decision.result.audio_bytes
            dsp_meta = {"dsp_enabled": False, "stages_applied": []}
        else:
            final_wav, dsp_meta = self.audio_processor.process(
                decision.result.audio_bytes,
                dsp_cfg,
                source_gender=decision.result.voice_gender,
            )

        meta: dict[str, Any] = {
            "chars": len(clean),
            "voice": decision.result.voice_name,
            "rate": rate or config.TTS_RATE,
            "profile": resolved_profile_name,
            "provider": decision.selected_provider,
            "primary_provider": decision.primary_provider,
            "fallback_used": decision.fallback_used,
            "attempted_providers": decision.attempted,
            "provider_failures": decision.failures,
            "cached": decision.result.cached,
            "dsp": dsp_meta,
        }
        return final_wav, meta

    async def synthesize(
        self,
        text: str,
        voice_id: str | None = None,
        rate: int | None = None,
        *,
        profile_name: str | None = None,
        provider: str | None = None,
        tts_mode: str | None = None,
        audio_processing: dict[str, Any] | None = None,
    ) -> tuple[bytes, dict[str, Any]]:
        return await asyncio.to_thread(
            self.synthesize_sync,
            text,
            voice_id=voice_id,
            rate=rate,
            profile_name=profile_name,
            provider=provider,
            tts_mode=tts_mode,
            audio_processing=audio_processing,
        )
