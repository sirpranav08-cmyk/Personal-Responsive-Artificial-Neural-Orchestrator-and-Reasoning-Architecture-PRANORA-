"""Hybrid TTS routing with automatic multi-tier fallback."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from .providers.base_provider import (
    BaseTTSProvider,
    TTSProviderError,
    TTSRequest,
    TTSResult,
)

logger = logging.getLogger("veronica.voice.router")


class TTSRoutingError(RuntimeError):
    """Raised only when every candidate TTS provider fails."""

    def __init__(self, message: str, attempts: list[dict[str, str]] | None = None) -> None:
        super().__init__(message)
        self.attempts = attempts or []


@dataclass
class RoutingDecision:
    result: TTSResult
    primary_provider: str
    selected_provider: str
    fallback_used: bool
    attempted: list[str] = field(default_factory=list)
    failures: list[dict[str, str]] = field(default_factory=list)


class TTSRouter:
    """Routes synthesis requests across cloud, offline, and legacy VERONICA providers."""

    def __init__(self, providers: dict[str, BaseTTSProvider]) -> None:
        self.providers = providers

    def build_chain(
        self,
        *,
        profile_name: str,
        force_legacy_default: bool,
        tts_mode: str,
        preferred_provider: str,
        cloud_fallback_enabled: bool,
        offline_fallback_enabled: bool,
        provider_override: str | None = None,
    ) -> list[str]:
        chain: list[str] = []

        def add(name: str | None) -> None:
            if name and name in self.providers and name not in chain:
                chain.append(name)

        if provider_override:
            add(provider_override)
            if tts_mode != "veronica":
                if provider_override == "cloud":
                    if offline_fallback_enabled:
                        add("offline")
                    add("veronica")
                elif provider_override == "offline":
                    if tts_mode == "hybrid" and cloud_fallback_enabled:
                        cloud = self.providers.get("cloud")
                        if cloud and cloud.is_available():
                            add("cloud")
                    add("veronica")
                elif provider_override == "veronica":
                    if offline_fallback_enabled:
                        add("offline")
            return chain

        # Preserve exact existing VERONICA voice behaviour when VERONICA profile is active.
        if force_legacy_default or profile_name == "VERONICA":
            add("veronica")
            if offline_fallback_enabled:
                add("offline")
            return chain

        if tts_mode == "offline":
            add("offline")
            add("veronica")
            return chain

        if tts_mode == "veronica":
            add("veronica")
            if offline_fallback_enabled:
                add("offline")
            return chain

        if tts_mode == "cloud":
            add("cloud")
            if offline_fallback_enabled:
                add("offline")
            add("veronica")
            return chain

        # Hybrid mode
        if preferred_provider == "cloud":
            add("cloud")
            if offline_fallback_enabled:
                add("offline")
            add("veronica")
        elif preferred_provider == "veronica":
            add("veronica")
            if offline_fallback_enabled:
                add("offline")
        else:
            # Default hybrid preference: offline neural first, optional cloud fallback, then veronica
            add("offline")
            if cloud_fallback_enabled:
                cloud = self.providers.get("cloud")
                if cloud and cloud.is_available():
                    add("cloud")
            add("veronica")

        return chain

    def synthesize(
        self,
        request: TTSRequest,
        *,
        tts_mode: str = "hybrid",
        preferred_provider: str = "offline",
        cloud_fallback_enabled: bool = True,
        offline_fallback_enabled: bool = True,
        provider_override: str | None = None,
    ) -> RoutingDecision:
        chain = self.build_chain(
            profile_name=request.profile.name,
            force_legacy_default=request.profile.force_legacy_by_default,
            tts_mode=tts_mode,
            preferred_provider=preferred_provider,
            cloud_fallback_enabled=cloud_fallback_enabled,
            offline_fallback_enabled=offline_fallback_enabled,
            provider_override=provider_override,
        )
        if not chain:
            raise TTSRoutingError("No TTS providers are registered.")

        primary = chain[0]
        attempted: list[str] = []
        failures: list[dict[str, str]] = []

        for name in chain:
            provider = self.providers.get(name)
            if not provider:
                continue
            attempted.append(name)
            try:
                result = provider.synthesize(request)
                fallback_used = name != primary
                if fallback_used:
                    logger.info(
                        "TTS fallback active for profile=%s: %s -> %s",
                        request.profile.name,
                        primary,
                        name,
                    )
                return RoutingDecision(
                    result=result,
                    primary_provider=primary,
                    selected_provider=name,
                    fallback_used=fallback_used,
                    attempted=attempted,
                    failures=failures,
                )
            except TTSProviderError as exc:
                logger.warning("TTS provider '%s' failed (%s): %s", name, exc.reason, exc)
                failures.append({"provider": name, "reason": exc.reason, "error": str(exc)})
            except Exception as exc:
                logger.warning("TTS provider '%s' raised %s: %s", name, type(exc).__name__, exc)
                failures.append(
                    {"provider": name, "reason": type(exc).__name__, "error": str(exc)}
                )

        summary = "; ".join(f"{f['provider']}: {f['error']}" for f in failures)
        raise TTSRoutingError(
            f"All TTS providers failed ({summary}).",
            attempts=failures,
        )
