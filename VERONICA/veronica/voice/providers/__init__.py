"""TTS provider implementations for PRANORA / VERONICA."""
from .base_provider import BaseTTSProvider, TTSProviderError, TTSRequest, TTSResult
from .cloud_provider import CloudNeuralProvider
from .offline_provider import OfflineNeuralProvider
from .veronica_provider import VeronicaLegacyProvider

__all__ = [
    "BaseTTSProvider",
    "CloudNeuralProvider",
    "OfflineNeuralProvider",
    "TTSProviderError",
    "TTSRequest",
    "TTSResult",
    "VeronicaLegacyProvider",
]
