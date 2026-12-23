"""Cloud neural TTS provider (ElevenLabs primary, optional OpenAI TTS).

Credentials are read strictly from environment variables (never stored in
config files, logs, or API responses).
"""
from __future__ import annotations

import io
import json
import os
import urllib.error
import urllib.request
import wave
from typing import Any

from .base_provider import BaseTTSProvider, TTSProviderError, TTSRequest, TTSResult

try:
    import httpx  # type: ignore
except ImportError:  # pragma: no cover
    httpx = None  # type: ignore

# ElevenLabs public premade voices (deep authoritative male "Adam" / "Marcus" / "George")
DEFAULT_ELEVENLABS_MALE_VOICE_ID = "pNInz6obpgDQGcFmaJgB"     # Adam (deep, narrative, authoritative)
DEFAULT_ELEVENLABS_FEMALE_VOICE_ID = "21m00Tcm4TlvDq8ikWAM"   # Rachel (natural)
DEFAULT_ELEVENLABS_MODEL = "eleven_multilingual_v2"


def _pcm16_to_wav(pcm_bytes: bytes, sample_rate: int = 22050) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


class CloudNeuralProvider(BaseTTSProvider):
    """Online neural TTS abstraction using ElevenLabs (or OpenAI TTS)."""

    name = "cloud"

    def __init__(self, cloud_backend: str = "elevenlabs", timeout_seconds: float = 18.0) -> None:
        self.cloud_backend = cloud_backend
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def _elevenlabs_key() -> str:
        return os.getenv("ELEVENLABS_API_KEY", "").strip()

    @staticmethod
    def _openai_key() -> str:
        return os.getenv("OPENAI_API_KEY", "").strip()

    def _active_backend(self) -> str:
        if self.cloud_backend == "openai" and self._openai_key():
            return "openai"
        if self._elevenlabs_key():
            return "elevenlabs"
        if self._openai_key():
            return "openai"
        return self.cloud_backend

    def is_available(self) -> bool:
        return bool(self._elevenlabs_key() or self._openai_key())

    def status(self) -> dict[str, Any]:
        el_ok = bool(self._elevenlabs_key())
        oai_ok = bool(self._openai_key())
        backend = self._active_backend()
        available = el_ok or oai_ok
        error = None if available else "ELEVENLABS_API_KEY is not set in environment"
        return {
            "provider": self.name,
            "engine": f"Cloud Neural TTS ({backend})",
            "backend": backend,
            "available": available,
            "elevenlabs_configured": el_ok,
            "openai_tts_configured": oai_ok,
            "env_var": "ELEVENLABS_API_KEY",
            "error": error,
        }

    def list_voices(self) -> list[dict[str, Any]]:
        return [
            {
                "id": os.getenv("ELEVENLABS_ULTRON_VOICE_ID", "").strip()
                or DEFAULT_ELEVENLABS_MALE_VOICE_ID,
                "name": "ElevenLabs Adam (Deep Authoritative)",
                "languages": ["en"],
                "gender": "male",
            },
            {
                "id": os.getenv("ELEVENLABS_VOICE_ID", "").strip()
                or DEFAULT_ELEVENLABS_FEMALE_VOICE_ID,
                "name": "ElevenLabs Rachel (Natural)",
                "languages": ["en"],
                "gender": "female",
            },
        ]

    def _resolve_elevenlabs_voice(self, request: TTSRequest) -> tuple[str, str]:
        if request.voice_id and len(request.voice_id) >= 10 and "\\" not in request.voice_id:
            return request.voice_id, "unknown"
        if request.profile.prefer_male_voice:
            vid = (
                os.getenv("ELEVENLABS_ULTRON_VOICE_ID", "").strip()
                or os.getenv("ELEVENLABS_VOICE_ID", "").strip()
                or DEFAULT_ELEVENLABS_MALE_VOICE_ID
            )
            return vid, "male"
        vid = os.getenv("ELEVENLABS_VOICE_ID", "").strip() or DEFAULT_ELEVENLABS_FEMALE_VOICE_ID
        return vid, "female"

    def _post_bytes(self, url: str, headers: dict[str, str], body: dict[str, Any]) -> bytes:
        payload_bytes = json.dumps(body).encode("utf-8")
        if httpx is not None:
            try:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    resp = client.post(url, headers=headers, json=body)
            except httpx.TimeoutException as exc:
                raise TTSProviderError(
                    "Cloud TTS request timed out.", retryable=True, reason="timeout"
                ) from exc
            except httpx.RequestError as exc:
                raise TTSProviderError(
                    f"Cloud TTS network error: {type(exc).__name__}",
                    retryable=True,
                    reason="network_error",
                ) from exc

            if resp.status_code == 401 or resp.status_code == 403:
                raise TTSProviderError(
                    "Cloud TTS authentication failed (check API key).",
                    retryable=True,
                    reason="auth_error",
                )
            if resp.status_code == 429:
                raise TTSProviderError(
                    "Cloud TTS rate limit exceeded.", retryable=True, reason="rate_limit"
                )
            if resp.status_code >= 400:
                detail = f"HTTP {resp.status_code}"
                try:
                    err_json = resp.json()
                    if isinstance(err_json, dict):
                        d = err_json.get("detail")
                        if isinstance(d, dict) and d.get("message"):
                            detail = f"HTTP {resp.status_code}: {d['message']}"
                        elif isinstance(d, str) and d:
                            detail = f"HTTP {resp.status_code}: {d}"
                        elif isinstance(err_json.get("error"), dict) and err_json["error"].get("message"):
                            detail = f"HTTP {resp.status_code}: {err_json['error']['message']}"
                except Exception:
                    pass
                raise TTSProviderError(
                    f"Cloud TTS returned {detail}.",
                    retryable=True,
                    reason="http_error",
                )
            return resp.content

        req = urllib.request.Request(url, data=payload_bytes, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            reason = (
                "auth_error" if exc.code in (401, 403)
                else "rate_limit" if exc.code == 429
                else "http_error"
            )
            raise TTSProviderError(
                f"Cloud TTS returned HTTP {exc.code}.", retryable=True, reason=reason
            ) from exc
        except Exception as exc:
            raise TTSProviderError(
                f"Cloud TTS network error: {type(exc).__name__}",
                retryable=True,
                reason="network_error",
            ) from exc

    def _synthesize_elevenlabs(self, request: TTSRequest) -> TTSResult:
        api_key = self._elevenlabs_key()
        if not api_key:
            raise TTSProviderError(
                "ELEVENLABS_API_KEY is not configured.",
                retryable=True,
                reason="missing_credentials",
            )
        voice_id, gender = self._resolve_elevenlabs_voice(request)
        model_id = os.getenv("ELEVENLABS_MODEL_ID", "").strip() or DEFAULT_ELEVENLABS_MODEL
        sample_rate = 22050
        url = (
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
            f"?output_format=pcm_{sample_rate}"
        )
        headers = {
            "xi-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/octet-stream",
        }
        body = {
            "text": request.text,
            "model_id": model_id,
            "voice_settings": {
                "stability": request.profile.elevenlabs_stability,
                "similarity_boost": request.profile.elevenlabs_similarity,
                "style": request.profile.elevenlabs_style,
                "use_speaker_boost": True,
            },
        }
        pcm = self._post_bytes(url, headers, body)
        if not pcm or len(pcm) < 32:
            raise TTSProviderError("ElevenLabs returned empty audio.", retryable=True, reason="empty")
        wav_bytes = _pcm16_to_wav(pcm, sample_rate=sample_rate)
        return TTSResult(
            audio_bytes=wav_bytes,
            provider=self.name,
            voice_name=f"elevenlabs:{voice_id}",
            sample_rate=sample_rate,
            voice_gender=gender,
            cached=False,
            metadata={"backend": "elevenlabs", "model_id": model_id},
        )

    def _synthesize_openai(self, request: TTSRequest) -> TTSResult:
        api_key = self._openai_key()
        if not api_key:
            raise TTSProviderError(
                "OPENAI_API_KEY is not configured.",
                retryable=True,
                reason="missing_credentials",
            )
        voice = (
            os.getenv("OPENAI_TTS_ULTRON_VOICE", "").strip() or "onyx"
            if request.profile.prefer_male_voice
            else os.getenv("OPENAI_TTS_VOICE", "").strip() or "nova"
        )
        model = os.getenv("OPENAI_TTS_MODEL", "").strip() or "tts-1"
        url = "https://api.openai.com/v1/audio/speech"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": model,
            "input": request.text,
            "voice": voice,
            "response_format": "wav",
        }
        wav_bytes = self._post_bytes(url, headers, body)
        if not wav_bytes or not wav_bytes.startswith(b"RIFF"):
            raise TTSProviderError("OpenAI TTS returned invalid WAV.", retryable=True, reason="invalid_audio")
        return TTSResult(
            audio_bytes=wav_bytes,
            provider=self.name,
            voice_name=f"openai:{voice}",
            sample_rate=24000,
            voice_gender="male" if voice in ("onyx", "echo", "fable") else "female",
            cached=False,
            metadata={"backend": "openai", "model": model},
        )

    def synthesize(self, request: TTSRequest) -> TTSResult:
        backend = self._active_backend()
        if backend == "openai":
            return self._synthesize_openai(request)
        return self._synthesize_elevenlabs(request)
