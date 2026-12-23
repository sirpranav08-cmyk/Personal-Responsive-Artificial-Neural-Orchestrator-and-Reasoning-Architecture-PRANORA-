"""Offline local neural TTS provider powered by Piper TTS with caching."""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import threading
import wave
from collections import OrderedDict
from pathlib import Path
from typing import Any

from ... import config
from .base_provider import BaseTTSProvider, TTSProviderError, TTSRequest, TTSResult

MALE_MODEL_HINTS = (
    "ryan",
    "alan",
    "danny",
    "northern_english_male",
    "joe",
    "bryce",
    "john",
    "kusal",
    "lessac",
)


def _infer_gender(model_name: str) -> str:
    low = model_name.lower()
    if any(k in low for k in ("ryan", "alan", "danny", "male", "joe", "bryce", "john")):
        return "male"
    if any(k in low for k in ("amy", "kristin", "kathleen", "jenny", "alba", "cori")):
        return "female"
    return "unknown"


class OfflineNeuralProvider(BaseTTSProvider):
    """Local neural TTS engine using Piper (Python API or CLI) + LRU/disk cache."""

    name = "offline"

    def __init__(self, cache_dir: Path | None = None, max_memory_cache: int = 48) -> None:
        self._lock = threading.RLock()
        self._loaded_voices: dict[str, Any] = {}
        self._memory_cache: OrderedDict[str, tuple[bytes, int, str]] = OrderedDict()
        self._max_memory_cache = max_memory_cache
        self._cache_dir = cache_dir or (config.DATA_DIR / "voice_cache" / "offline")

    def _voice_search_dirs(self) -> list[Path]:
        dirs: list[Path] = []
        env_dir = os.getenv("VERONICA_PIPER_DIR", "").strip()
        if env_dir:
            dirs.append(Path(env_dir))
        dirs.extend(
            [
                config.BASE_DIR / "data" / "piper_voice",
                config.BASE_DIR / "agent" / "data" / "piper_voice",
                config.DATA_DIR / "piper_voice",
            ]
        )
        seen: list[Path] = []
        for d in dirs:
            if d not in seen:
                seen.append(d)
        return seen

    def discover_models(self) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        seen_names: set[str] = set()
        for directory in self._voice_search_dirs():
            if not directory.is_dir():
                continue
            for onnx_path in sorted(directory.glob("*.onnx")):
                if onnx_path.name in seen_names:
                    continue
                seen_names.add(onnx_path.name)
                cfg_path = Path(str(onnx_path) + ".json")
                sr = 22050
                lang = "en"
                if cfg_path.is_file():
                    try:
                        meta = json.loads(cfg_path.read_text(encoding="utf-8"))
                        sr = int((meta.get("audio") or {}).get("sample_rate") or 22050)
                        lang = str((meta.get("espeak") or {}).get("voice") or "en")
                    except Exception:
                        pass
                found.append(
                    {
                        "id": onnx_path.name,
                        "name": onnx_path.stem,
                        "path": str(onnx_path),
                        "sample_rate": sr,
                        "languages": [lang.split("-")[0]],
                        "gender": _infer_gender(onnx_path.name),
                    }
                )
        return found

    @staticmethod
    def _piper_python_available() -> bool:
        try:
            import piper  # noqa: F401
            return True
        except Exception:
            return False

    @staticmethod
    def _piper_cli_path() -> str | None:
        env_bin = os.getenv("VERONICA_PIPER_BIN", "").strip()
        if env_bin and Path(env_bin).is_file():
            return env_bin
        return shutil.which("piper")

    def is_available(self) -> bool:
        has_runtime = self._piper_python_available() or (self._piper_cli_path() is not None)
        return bool(has_runtime and self.discover_models())

    def list_voices(self) -> list[dict[str, Any]]:
        return self.discover_models()

    def status(self) -> dict[str, Any]:
        models = self.discover_models()
        py_ok = self._piper_python_available()
        cli_bin = self._piper_cli_path()
        runtime_ok = py_ok or bool(cli_bin)
        error: str | None = None
        if not runtime_ok:
            error = "piper-tts is not installed (pip install piper-tts)"
        elif not models:
            error = "No Piper .onnx voice model found in VERONICA/data/piper_voice/"

        male_installed = any(m["gender"] == "male" for m in models)
        return {
            "provider": self.name,
            "engine": "Piper Neural TTS (local, offline)",
            "available": bool(runtime_ok and models),
            "runtime_available": runtime_ok,
            "runtime_mode": "python" if py_ok else ("cli" if cli_bin else "missing"),
            "models": models,
            "male_model_installed": male_installed,
            "error": error,
        }

    def _select_model(self, request: TTSRequest) -> dict[str, Any]:
        models = self.discover_models()
        if not models:
            raise TTSProviderError(
                "No local Piper .onnx voice model found in data/piper_voice/.",
                retryable=True,
                reason="no_model",
            )

        requested = (request.preferred_model or request.voice_id or "").strip()
        if requested:
            for m in models:
                if requested in (m["id"], m["name"], m["path"]):
                    return m

        if request.profile.prefer_male_voice:
            for hint in MALE_MODEL_HINTS:
                for m in models:
                    if hint in m["name"].lower():
                        return m

        return models[0]

    def _cache_key(self, text: str, model_id: str, length_scale: float,
                   noise_scale: float, noise_w: float) -> str:
        raw = f"{model_id}|{length_scale:.3f}|{noise_scale:.3f}|{noise_w:.3f}|{text}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _get_cached(self, key: str) -> tuple[bytes, int, str] | None:
        with self._lock:
            if key in self._memory_cache:
                self._memory_cache.move_to_end(key)
                return self._memory_cache[key]
        disk_wav = self._cache_dir / f"{key}.wav"
        if disk_wav.is_file():
            try:
                data = disk_wav.read_bytes()
                with wave.open(io.BytesIO(data), "rb") as wf:
                    sr = wf.getframerate()
                return data, sr, "cached"
            except Exception:
                pass
        return None

    def _put_cache(self, key: str, data: bytes, sr: int, gender: str) -> None:
        with self._lock:
            self._memory_cache[key] = (data, sr, gender)
            self._memory_cache.move_to_end(key)
            while len(self._memory_cache) > self._max_memory_cache:
                self._memory_cache.popitem(last=False)
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            (self._cache_dir / f"{key}.wav").write_bytes(data)
        except OSError:
            pass

    def _synthesize_python(self, model_path: str, text: str, length_scale: float,
                           noise_scale: float, noise_w: float,
                           sentence_silence: float) -> tuple[bytes, int]:
        from piper.voice import PiperVoice  # type: ignore

        with self._lock:
            voice = self._loaded_voices.get(model_path)
            if voice is None:
                cfg_path = model_path + ".json"
                voice = PiperVoice.load(
                    model_path,
                    config_path=cfg_path if Path(cfg_path).is_file() else None,
                    use_cuda=False,
                )
                self._loaded_voices[model_path] = voice

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav_file:
            # Handle both piper-tts 1.2 synthesize(...) and SynthesisConfig in newer versions
            try:
                from piper.config import SynthesisConfig  # type: ignore

                syn_cfg = SynthesisConfig(
                    length_scale=length_scale,
                    noise_scale=noise_scale,
                    noise_w_scale=noise_w,
                )
                voice.synthesize_wav(text, wav_file, syn_config=syn_cfg)
            except Exception:
                voice.synthesize(
                    text,
                    wav_file,
                    length_scale=length_scale,
                    noise_scale=noise_scale,
                    noise_w=noise_w,
                    sentence_silence=sentence_silence,
                )
        data = buf.getvalue()
        with wave.open(io.BytesIO(data), "rb") as wf:
            sr = wf.getframerate()
        return data, sr

    def _synthesize_cli(self, cli_bin: str, model_path: str, text: str,
                        length_scale: float, noise_scale: float,
                        noise_w: float, sentence_silence: float) -> tuple[bytes, int]:
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".wav", dir=tempfile.gettempdir())
        tmp.close()
        try:
            cmd = [
                cli_bin,
                "--model", model_path,
                "--output_file", tmp.name,
                "--length_scale", f"{length_scale:.3f}",
                "--noise_scale", f"{noise_scale:.3f}",
                "--noise_w", f"{noise_w:.3f}",
                "--sentence_silence", f"{sentence_silence:.3f}",
            ]
            proc = subprocess.run(
                cmd,
                input=text.encode("utf-8"),
                capture_output=True,
                timeout=45,
            )
            if proc.returncode != 0:
                err = proc.stderr.decode("utf-8", "ignore")[:300]
                raise TTSProviderError(
                    f"Piper CLI exited {proc.returncode}: {err}",
                    retryable=True,
                    reason="cli_failed",
                )
            data = Path(tmp.name).read_bytes()
        finally:
            try:
                os.unlink(tmp.name)
            except OSError:
                pass

        if not data:
            raise TTSProviderError("Piper CLI produced empty audio.", retryable=True, reason="empty")
        with wave.open(io.BytesIO(data), "rb") as wf:
            sr = wf.getframerate()
        return data, sr

    def synthesize(self, request: TTSRequest) -> TTSResult:
        py_ok = self._piper_python_available()
        cli_bin = None if py_ok else self._piper_cli_path()
        if not py_ok and not cli_bin:
            raise TTSProviderError(
                "Offline neural TTS (piper-tts) is not installed.",
                retryable=True,
                reason="missing_dependency",
            )

        model = self._select_model(request)
        length_scale = float(request.profile.piper_length_scale)
        if request.rate and request.rate > 0:
            # Convert WPM-style override (175 baseline) softly into length_scale
            length_scale = max(0.55, min(1.65, 175.0 / float(request.rate)))
        noise_scale = float(request.profile.piper_noise_scale)
        noise_w = float(request.profile.piper_noise_w)
        sentence_silence = float(request.profile.piper_sentence_silence)

        cache_key = self._cache_key(request.text, model["id"], length_scale, noise_scale, noise_w)
        if request.use_cache:
            cached = self._get_cached(cache_key)
            if cached is not None:
                data, sr, _ = cached
                return TTSResult(
                    audio_bytes=data,
                    provider=self.name,
                    voice_name=model["id"],
                    sample_rate=sr,
                    voice_gender=model["gender"],
                    cached=True,
                    metadata={"model_path": model["path"], "runtime": "cache"},
                )

        if py_ok:
            try:
                data, sr = self._synthesize_python(
                    model["path"], request.text, length_scale, noise_scale, noise_w, sentence_silence
                )
                runtime = "piper-python"
            except Exception as exc:
                raise TTSProviderError(
                    f"Piper synthesis failed: {exc}", retryable=True, reason="synthesis_error"
                ) from exc
        else:
            data, sr = self._synthesize_cli(
                cli_bin or "piper", model["path"], request.text,
                length_scale, noise_scale, noise_w, sentence_silence,
            )
            runtime = "piper-cli"

        if request.use_cache:
            self._put_cache(cache_key, data, sr, model["gender"])

        return TTSResult(
            audio_bytes=data,
            provider=self.name,
            voice_name=model["id"],
            sample_rate=sr,
            voice_gender=model["gender"],
            cached=False,
            metadata={"model_path": model["path"], "runtime": runtime},
        )
