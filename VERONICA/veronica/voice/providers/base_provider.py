"""Base interfaces and data models for PRANORA TTS providers."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..voice_profiles import VoiceProfile


class TTSProviderError(RuntimeError):
    """Raised when a TTS provider fails or is unavailable."""

    def __init__(self, message: str, *, retryable: bool = True, reason: str = "error") -> None:
        super().__init__(message)
        self.retryable = retryable
        self.reason = reason


@dataclass
class TTSRequest:
    """Normalized synthesis request passed to TTS providers."""

    text: str
    profile: VoiceProfile
    voice_id: str | None = None
    rate: int | None = None
    language: str | None = None
    preferred_model: str | None = None
    use_cache: bool = True


@dataclass
class TTSResult:
    """Raw audio returned by a TTS provider prior to DSP post-processing."""

    audio_bytes: bytes
    provider: str
    voice_name: str
    sample_rate: int = 22050
    voice_gender: str = "unknown"  # "male", "female", "unknown"
    cached: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


class BaseTTSProvider(ABC):
    """Abstract base class for offline, cloud, and legacy TTS providers."""

    name: str = "base"

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if this provider can currently accept synthesis requests."""

    @abstractmethod
    def status(self) -> dict[str, Any]:
        """Return non-sensitive diagnostic status for UI & /api/voice/status."""

    def list_voices(self) -> list[dict[str, Any]]:
        """Return available voices for this provider."""
        return []

    @abstractmethod
    def synthesize(self, request: TTSRequest) -> TTSResult:
        """Synthesize WAV bytes synchronously (called inside worker thread by VoiceManager)."""
