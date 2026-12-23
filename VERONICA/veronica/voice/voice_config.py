"""Configuration management, validation, and persistence for PRANORA voice."""
from __future__ import annotations

import copy
import json
import logging
import threading
from pathlib import Path
from typing import Any

from .voice_profiles import PROFILE_NAMES, get_profile, normalize_profile_name

logger = logging.getLogger("veronica.voice.config")

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = PACKAGE_DIR / "config" / "voice_config.json"

VALID_TTS_MODES = ("hybrid", "offline", "cloud", "veronica")
VALID_PROVIDERS = ("offline", "cloud", "veronica")
VALID_CLOUD_PROVIDERS = ("elevenlabs", "openai")

AUDIO_BOUNDS: dict[str, tuple[type, float | None, float | None]] = {
    "enabled": (bool, None, None),
    "pitch": (float, -12.0, 12.0),
    "speed": (float, 0.5, 2.0),
    "bass": (float, 0.5, 2.0),
    "metallic_resonance": (float, 0.0, 0.6),
    "distortion": (float, 0.0, 0.25),
    "compression": (bool, None, None),
    "noise_reduction": (bool, None, None),
    "normalize": (bool, None, None),
    "sentence_pause_ms": (int, 0, 1000),
    "formant_shift": (float, -0.35, 0.35),
}

_config_lock = threading.RLock()


def _default_config() -> dict[str, Any]:
    veronica_dsp = get_profile("VERONICA").audio_processing.to_dict()
    return {
        "active_profile": "VERONICA",
        "tts_mode": "hybrid",
        "preferred_provider": "offline",
        "cloud_provider": "elevenlabs",
        "cloud_fallback_enabled": True,
        "offline_fallback_enabled": True,
        "cache_enabled": True,
        "offline_models": {
            "VERONICA": "en_US-amy-medium.onnx",
            "ULTRON": "en_US-ryan-medium.onnx",
            "NATURAL": "en_US-amy-medium.onnx",
            "CUSTOM": "en_US-ryan-medium.onnx",
        },
        "audio_processing": veronica_dsp,
    }


def _coerce_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        lowered = val.strip().lower()
        if lowered in ("true", "1", "yes", "on"):
            return True
        if lowered in ("false", "0", "no", "off"):
            return False
    raise ValueError(f"Expected boolean, got {val!r}")


def validate_audio_processing(raw: dict[str, Any] | None,
                              base: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate and clamp audio processing parameters."""
    result = dict(base or _default_config()["audio_processing"])
    if not isinstance(raw, dict):
        return result
    for key, (caster, low, high) in AUDIO_BOUNDS.items():
        if key not in raw or raw[key] is None:
            continue
        val = raw[key]
        try:
            coerced = _coerce_bool(val) if caster is bool else caster(val)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid audio_processing.{key}: {val!r}") from exc
        if low is not None and high is not None and isinstance(coerced, (int, float)):
            coerced = max(low, min(high, coerced))
        result[key] = coerced
    return result


def validate_voice_config(raw: dict[str, Any] | None,
                          current: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge and validate a full voice configuration payload."""
    cfg = copy.deepcopy(current or _default_config())
    if not isinstance(raw, dict):
        return cfg

    if "active_profile" in raw and raw["active_profile"] is not None:
        profile = str(raw["active_profile"]).strip().upper()
        if profile not in PROFILE_NAMES:
            raise ValueError(
                f"Unknown voice profile {profile!r}. Expected one of {', '.join(PROFILE_NAMES)}."
            )
        cfg["active_profile"] = profile

    if "tts_mode" in raw and raw["tts_mode"] is not None:
        mode = str(raw["tts_mode"]).strip().lower()
        if mode not in VALID_TTS_MODES:
            raise ValueError(
                f"Invalid tts_mode {mode!r}. Expected one of {', '.join(VALID_TTS_MODES)}."
            )
        cfg["tts_mode"] = mode

    if "preferred_provider" in raw and raw["preferred_provider"] is not None:
        prov = str(raw["preferred_provider"]).strip().lower()
        if prov not in VALID_PROVIDERS:
            raise ValueError(
                f"Invalid preferred_provider {prov!r}. Expected one of {', '.join(VALID_PROVIDERS)}."
            )
        cfg["preferred_provider"] = prov

    if "cloud_provider" in raw and raw["cloud_provider"] is not None:
        cloud = str(raw["cloud_provider"]).strip().lower()
        if cloud not in VALID_CLOUD_PROVIDERS:
            raise ValueError(
                f"Invalid cloud_provider {cloud!r}. Expected one of {', '.join(VALID_CLOUD_PROVIDERS)}."
            )
        cfg["cloud_provider"] = cloud

    for bool_key in ("cloud_fallback_enabled", "offline_fallback_enabled", "cache_enabled"):
        if bool_key in raw and raw[bool_key] is not None:
            cfg[bool_key] = _coerce_bool(raw[bool_key])

    if "offline_models" in raw and isinstance(raw["offline_models"], dict):
        models = dict(cfg.get("offline_models") or {})
        for k, v in raw["offline_models"].items():
            prof = normalize_profile_name(k)
            if v:
                models[prof] = str(v).strip()
        cfg["offline_models"] = models

    if "audio_processing" in raw and raw["audio_processing"] is not None:
        cfg["audio_processing"] = validate_audio_processing(
            raw["audio_processing"], cfg.get("audio_processing")
        )

    return cfg


class VoiceConfigStore:
    """Thread-safe configuration store backed by voice_config.json and optional DB sync."""

    def __init__(self, path: Path | None = None, *, sync_db: bool | None = None) -> None:
        self.path = Path(path or DEFAULT_CONFIG_PATH)
        # Only sync with veronica.db by default when using the primary config file.
        self.sync_db = (path is None) if sync_db is None else bool(sync_db)
        self._cache: dict[str, Any] | None = None

    def load(self) -> dict[str, Any]:
        with _config_lock:
            if self._cache is not None:
                return copy.deepcopy(self._cache)
            base = _default_config()
            if self.path.is_file():
                try:
                    loaded = json.loads(self.path.read_text(encoding="utf-8"))
                    base = validate_voice_config(loaded, base)
                except Exception as exc:
                    logger.warning("Failed to load %s (%s); using defaults.", self.path, exc)
            if self.sync_db:
                self._merge_from_db(base)
            self._cache = copy.deepcopy(base)
            return copy.deepcopy(base)

    def save(self, cfg: dict[str, Any]) -> dict[str, Any]:
        with _config_lock:
            validated = validate_voice_config(cfg, self.load())
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(validated, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            self._cache = copy.deepcopy(validated)
            if self.sync_db:
                self._sync_to_db(validated)
            return copy.deepcopy(validated)

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        with _config_lock:
            current = self.load()
            # When switching profile without explicit audio_processing overrides,
            # apply the target profile's preset audio_processing parameters.
            next_patch = dict(patch or {})
            if "active_profile" in next_patch and "audio_processing" not in next_patch:
                prof_name = str(next_patch["active_profile"]).strip().upper()
                if prof_name in PROFILE_NAMES and prof_name != current.get("active_profile"):
                    if prof_name != "CUSTOM":
                        next_patch["audio_processing"] = get_profile(prof_name).audio_processing.to_dict()
            merged = validate_voice_config(next_patch, current)
            return self.save(merged)

    def reset_cache(self) -> None:
        with _config_lock:
            self._cache = None

    @staticmethod
    def _merge_from_db(cfg: dict[str, Any]) -> None:
        """Pull persisted voice keys from veronica.db if available (migration-safe)."""
        try:
            from .. import db  # type: ignore

            raw_profile = db.get_setting("voice_profile")
            if raw_profile and str(raw_profile).upper() in PROFILE_NAMES:
                cfg["active_profile"] = str(raw_profile).upper()
            raw_mode = db.get_setting("tts_mode")
            if raw_mode in VALID_TTS_MODES:
                cfg["tts_mode"] = raw_mode
            raw_pref = db.get_setting("tts_preferred_provider")
            if raw_pref in VALID_PROVIDERS:
                cfg["preferred_provider"] = raw_pref
            raw_proc = db.get_setting("voice_audio_processing")
            if isinstance(raw_proc, dict):
                cfg["audio_processing"] = validate_audio_processing(
                    raw_proc, cfg.get("audio_processing")
                )
        except Exception:
            pass

    @staticmethod
    def _sync_to_db(cfg: dict[str, Any]) -> None:
        try:
            from .. import db  # type: ignore

            db.set_setting("voice_profile", cfg["active_profile"])
            db.set_setting("tts_mode", cfg["tts_mode"])
            db.set_setting("tts_preferred_provider", cfg["preferred_provider"])
            db.set_setting("voice_audio_processing", cfg["audio_processing"])
        except Exception:
            pass
