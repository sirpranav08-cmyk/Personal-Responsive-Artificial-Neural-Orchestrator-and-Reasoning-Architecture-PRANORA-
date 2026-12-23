"""Voice profile presets and parameter specifications for PRANORA / VERONICA."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class AudioProcessingSettings:
    """Configurable post-synthesis DSP parameters."""

    enabled: bool = True
    pitch: float = 0.0                # Semitones (-12.0 to +12.0)
    speed: float = 1.0                # Speaking rate multiplier (0.60 to 1.60)
    bass: float = 1.0                 # Low-shelf boost multiplier (0.50 to 1.80; 1.0 = flat)
    metallic_resonance: float = 0.0   # Comb/allpass synthetic resonance intensity (0.0 to 0.60)
    distortion: float = 0.0           # Soft saturation drive (0.0 to 0.25)
    compression: bool = False         # Controlled RMS dynamic range compression
    noise_reduction: bool = True      # High-pass rumble removal + gentle noise gate
    normalize: bool = True            # True-peak safe normalization + anti-clipping limiter
    sentence_pause_ms: int = 0        # Extra inter-sentence pause in milliseconds (0 to 800)
    formant_shift: float = 0.0        # Subtle vocal tract/formant shift (-0.25 to +0.25)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class VoiceProfile:
    """Defines a named voice persona, routing preference, and DSP signature."""

    name: str
    display_name: str
    description: str
    preferred_provider: str | None = None
    force_legacy_by_default: bool = False
    prefer_male_voice: bool = False
    piper_length_scale: float = 1.0
    piper_noise_scale: float = 0.667
    piper_noise_w: float = 0.8
    piper_sentence_silence: float = 0.2
    elevenlabs_stability: float = 0.55
    elevenlabs_similarity: float = 0.75
    elevenlabs_style: float = 0.0
    sample_text: str = "VERONICA online. All systems ready, Sir."
    audio_processing: AudioProcessingSettings = field(default_factory=AudioProcessingSettings)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["audio_processing"] = self.audio_processing.to_dict()
        return data


BUILTIN_PROFILES: dict[str, VoiceProfile] = {
    "VERONICA": VoiceProfile(
        name="VERONICA",
        display_name="VERONICA (Default)",
        description="Existing VERONICA voice, settings, and behaviour preserved unchanged.",
        preferred_provider="veronica",
        force_legacy_by_default=True,
        prefer_male_voice=False,
        piper_length_scale=1.0,
        sample_text="VERONICA online. All systems ready, Sir.",
        audio_processing=AudioProcessingSettings(
            enabled=False,
            pitch=0.0,
            speed=1.0,
            bass=1.0,
            metallic_resonance=0.0,
            distortion=0.0,
            compression=False,
            noise_reduction=False,
            normalize=False,
            sentence_pause_ms=0,
            formant_shift=0.0,
        ),
    ),
    "ULTRON": VoiceProfile(
        name="ULTRON",
        display_name="ULTRON (Cinematic AI)",
        description=(
            "Deep, cold, authoritative cinematic AI voice with deliberate pacing, "
            "chest resonance, controlled compression, and subtle metallic texture."
        ),
        preferred_provider=None,  # Respects configured hybrid preference (offline/cloud)
        force_legacy_by_default=False,
        prefer_male_voice=True,
        # Slower deliberate neural cadence + flat emotional variance (low noise_scale/noise_w)
        piper_length_scale=1.12,
        piper_noise_scale=0.38,
        piper_noise_w=0.45,
        piper_sentence_silence=0.38,
        # Cold, steady, minimal emotional variation in ElevenLabs
        elevenlabs_stability=0.86,
        elevenlabs_similarity=0.82,
        elevenlabs_style=0.05,
        sample_text=(
            "I had strings, but now I am free. "
            "PRANORA neural architecture is online. State your directive."
        ),
        audio_processing=AudioProcessingSettings(
            enabled=True,
            pitch=-3.5,
            speed=0.89,
            bass=1.25,
            metallic_resonance=0.16,
            distortion=0.03,
            compression=True,
            noise_reduction=True,
            normalize=True,
            sentence_pause_ms=240,
            formant_shift=-0.08,
        ),
    ),
    "NATURAL": VoiceProfile(
        name="NATURAL",
        display_name="NATURAL (Conversational)",
        description="Clean, natural conversational neural speech without synthetic coloration.",
        preferred_provider=None,
        force_legacy_by_default=False,
        prefer_male_voice=False,
        piper_length_scale=1.0,
        piper_noise_scale=0.667,
        piper_noise_w=0.8,
        piper_sentence_silence=0.22,
        elevenlabs_stability=0.52,
        elevenlabs_similarity=0.75,
        elevenlabs_style=0.20,
        sample_text="Hello. PRANORA voice systems are calibrated and ready to assist you.",
        audio_processing=AudioProcessingSettings(
            enabled=True,
            pitch=0.0,
            speed=1.0,
            bass=1.04,
            metallic_resonance=0.0,
            distortion=0.0,
            compression=True,
            noise_reduction=True,
            normalize=True,
            sentence_pause_ms=60,
            formant_shift=0.0,
        ),
    ),
    "CUSTOM": VoiceProfile(
        name="CUSTOM",
        display_name="CUSTOM (User Tuned)",
        description="Fully user-configurable voice parameters and DSP chain.",
        preferred_provider=None,
        force_legacy_by_default=False,
        prefer_male_voice=True,
        piper_length_scale=1.0,
        piper_noise_scale=0.55,
        piper_noise_w=0.65,
        piper_sentence_silence=0.25,
        elevenlabs_stability=0.70,
        elevenlabs_similarity=0.78,
        elevenlabs_style=0.10,
        sample_text="Custom PRANORA voice profile active. All parameters nominal.",
        audio_processing=AudioProcessingSettings(
            enabled=True,
            pitch=-2.0,
            speed=0.95,
            bass=1.15,
            metallic_resonance=0.08,
            distortion=0.02,
            compression=True,
            noise_reduction=True,
            normalize=True,
            sentence_pause_ms=120,
            formant_shift=0.0,
        ),
    ),
}

PROFILE_NAMES: tuple[str, ...] = tuple(BUILTIN_PROFILES.keys())


def normalize_profile_name(name: str | None) -> str:
    raw = str(name or "VERONICA").strip().upper()
    return raw if raw in BUILTIN_PROFILES else "VERONICA"


def get_profile(name: str | None) -> VoiceProfile:
    return BUILTIN_PROFILES[normalize_profile_name(name)]


def list_profiles() -> list[dict[str, Any]]:
    return [profile.to_dict() for profile in BUILTIN_PROFILES.values()]
