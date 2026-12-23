"""Unit and integration tests for PRANORA hybrid TTS and ULTRON voice profile."""
from __future__ import annotations

import array
import asyncio
import importlib.util
import io
import json
import math
import os
import py_compile
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

VERONICA_ROOT = Path(__file__).resolve().parents[1]
if str(VERONICA_ROOT) not in sys.path:
    sys.path.insert(0, str(VERONICA_ROOT))

# Direct import of voice submodules works even when optional server deps (fastapi/httpx)
# are absent in minimal test environments, while full package import is also tested below.
from veronica.voice.audio_processor import AudioProcessor, _read_wav_pcm  # noqa: E402
from veronica.voice.providers.base_provider import (  # noqa: E402
    BaseTTSProvider,
    TTSProviderError,
    TTSRequest,
    TTSResult,
)
from veronica.voice.providers.cloud_provider import (  # noqa: E402
    CloudNeuralProvider,
    _pcm16_to_wav,
)
from veronica.voice.providers.offline_provider import OfflineNeuralProvider  # noqa: E402
from veronica.voice.tts_router import TTSRouter, TTSRoutingError  # noqa: E402
from veronica.voice.voice_config import VoiceConfigStore, validate_voice_config  # noqa: E402
from veronica.voice.voice_manager import VoiceManager, clean_for_speech  # noqa: E402
from veronica.voice.voice_profiles import (  # noqa: E402
    PROFILE_NAMES,
    get_profile,
    list_profiles,
)


def _synth_vocal_test_wav(
    f0_hz: float = 165.0,
    sr: int = 22050,
    phrase_sec: float = 0.45,
    pause_sec: float = 0.16,
) -> bytes:
    """Create a realistic speech-like harmonic signal with two phrases separated by silence."""
    samples: list[float] = []
    # Phrase 1
    n1 = int(sr * phrase_sec)
    for i in range(n1):
        t = i / sr
        env = math.sin(math.pi * i / n1) ** 0.5
        sig = (
            0.55 * math.sin(2 * math.pi * f0_hz * t)
            + 0.25 * math.sin(2 * math.pi * 2 * f0_hz * t)
            + 0.12 * math.sin(2 * math.pi * 3 * f0_hz * t)
            + 0.06 * math.sin(2 * math.pi * 5 * f0_hz * t)
        )
        samples.append(0.65 * env * sig)
    # Inter-sentence pause
    samples.extend([0.0] * int(sr * pause_sec))
    # Phrase 2
    n2 = int(sr * phrase_sec)
    for i in range(n2):
        t = i / sr
        env = math.sin(math.pi * i / n2) ** 0.5
        sig = (
            0.55 * math.sin(2 * math.pi * (f0_hz * 0.96) * t)
            + 0.25 * math.sin(2 * math.pi * 2 * (f0_hz * 0.96) * t)
            + 0.12 * math.sin(2 * math.pi * 3 * (f0_hz * 0.96) * t)
        )
        samples.append(0.65 * env * sig)

    pcm = array.array("h", (max(-32767, min(32767, int(s * 32767))) for s in samples))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def _estimate_f0_autocorr(samples: list[float], sr: int, min_hz: float = 60.0, max_hz: float = 320.0) -> float:
    """Simple autocorrelation pitch estimator on the active first-phrase window."""
    start = int(0.08 * sr)
    win = samples[start : start + int(0.25 * sr)]
    if len(win) < 100:
        return 0.0
    min_lag = max(1, int(sr / max_hz))
    max_lag = min(len(win) // 2, int(sr / min_hz))
    best_lag = min_lag
    best_corr = -1e18
    for lag in range(min_lag, max_lag + 1):
        corr = sum(win[i] * win[i + lag] for i in range(len(win) - lag))
        if corr > best_corr:
            best_corr = corr
            best_lag = lag
    return sr / best_lag


class StubProvider(BaseTTSProvider):
    def __init__(self, name: str, wav_bytes: bytes | None = None, fail_reason: str | None = None,
                 gender: str = "unknown") -> None:
        self.name = name
        self.wav_bytes = wav_bytes or _synth_vocal_test_wav()
        self.fail_reason = fail_reason
        self.gender = gender
        self.calls = 0

    def is_available(self) -> bool:
        return self.fail_reason is None

    def status(self) -> dict:
        return {"provider": self.name, "available": self.is_available(), "error": self.fail_reason}

    def synthesize(self, request: TTSRequest) -> TTSResult:
        self.calls += 1
        if self.fail_reason:
            raise TTSProviderError(f"{self.name} failed: {self.fail_reason}", reason=self.fail_reason)
        return TTSResult(
            audio_bytes=self.wav_bytes,
            provider=self.name,
            voice_name=f"{self.name}-voice",
            sample_rate=22050,
            voice_gender=self.gender,
        )


class TestVoiceProfilesAndConfig(unittest.TestCase):
    def test_builtin_profiles_exist_and_veronica_is_default(self):
        self.assertEqual(PROFILE_NAMES, ("VERONICA", "ULTRON", "NATURAL", "CUSTOM"))
        profiles = {p["name"]: p for p in list_profiles()}
        self.assertTrue(profiles["VERONICA"]["force_legacy_by_default"])
        self.assertFalse(profiles["VERONICA"]["audio_processing"]["enabled"])
        self.assertTrue(profiles["ULTRON"]["prefer_male_voice"])
        self.assertTrue(profiles["ULTRON"]["audio_processing"]["enabled"])
        self.assertLess(profiles["ULTRON"]["audio_processing"]["pitch"], 0.0)
        self.assertLess(profiles["ULTRON"]["audio_processing"]["speed"], 1.0)
        self.assertGreater(profiles["ULTRON"]["audio_processing"]["metallic_resonance"], 0.0)

    def test_config_persistence_and_profile_switching(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = Path(tmpdir) / "voice_config.json"
            store = VoiceConfigStore(cfg_path)
            initial = store.load()
            self.assertEqual(initial["active_profile"], "VERONICA")

            updated = store.update({"active_profile": "ULTRON", "tts_mode": "hybrid"})
            self.assertEqual(updated["active_profile"], "ULTRON")
            self.assertAlmostEqual(updated["audio_processing"]["pitch"], -3.5, places=1)

            # Reload from fresh store instance (simulates restart)
            reloaded = VoiceConfigStore(cfg_path).load()
            self.assertEqual(reloaded["active_profile"], "ULTRON")
            self.assertEqual(reloaded["tts_mode"], "hybrid")

            # Switch to NATURAL, then CUSTOM, then back to VERONICA
            store.update({"active_profile": "NATURAL"})
            self.assertEqual(store.load()["audio_processing"]["metallic_resonance"], 0.0)

            store.update({
                "active_profile": "CUSTOM",
                "audio_processing": {"pitch": -4.0, "speed": 0.92, "metallic_resonance": 0.2},
            })
            custom = VoiceConfigStore(cfg_path).load()
            self.assertEqual(custom["active_profile"], "CUSTOM")
            self.assertAlmostEqual(custom["audio_processing"]["pitch"], -4.0, places=2)

            store.update({"active_profile": "VERONICA"})
            self.assertEqual(VoiceConfigStore(cfg_path).load()["active_profile"], "VERONICA")

    def test_config_validation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            validate_voice_config({"active_profile": "INVALID_PROFILE"})
        with self.assertRaises(ValueError):
            validate_voice_config({"tts_mode": "teleport"})
        with self.assertRaises(ValueError):
            validate_voice_config({"preferred_provider": "nonexistent"})


class TestAudioProcessorDSP(unittest.TestCase):
    def test_ultron_dsp_lowers_pitch_slows_speed_adds_pauses_without_clipping(self):
        raw_wav = _synth_vocal_test_wav(f0_hz=175.0, sr=22050, phrase_sec=0.45, pause_sec=0.16)
        raw_samples, sr = _read_wav_pcm(raw_wav)
        raw_f0 = _estimate_f0_autocorr(raw_samples, sr)

        proc = AudioProcessor()
        ultron_dsp = get_profile("ULTRON").audio_processing.to_dict()
        out_wav, meta = proc.process(raw_wav, ultron_dsp, source_gender="male")

        self.assertTrue(out_wav.startswith(b"RIFF"))
        self.assertTrue(meta["dsp_enabled"])
        self.assertIn("metallic_resonance", meta["stages_applied"])
        self.assertIn("compression", meta["stages_applied"])
        self.assertIn("soft_saturation", meta["stages_applied"])

        out_samples, out_sr = _read_wav_pcm(out_wav)
        self.assertEqual(out_sr, sr)

        # Verify deliberate slower speed + pause expansion lengthened audio
        self.assertGreater(len(out_samples), len(raw_samples) * 1.15)

        # Verify pitch lowered cleanly (~-3.5 semitones => ~0.817x of raw_f0)
        out_f0 = _estimate_f0_autocorr(out_samples, out_sr)
        self.assertGreater(out_f0, 80.0)
        self.assertLess(out_f0, raw_f0 * 0.90)

        # Verify zero clipping and smooth fade-in / fade-out
        peak = max(abs(s) for s in out_samples)
        rms = math.sqrt(sum(s * s for s in out_samples) / len(out_samples))
        self.assertLessEqual(peak, 0.95)
        self.assertGreater(rms, 0.05)
        self.assertLess(abs(out_samples[0]), 0.01)
        self.assertLess(abs(out_samples[-1]), 0.01)

    def test_dsp_bypass_and_individual_effect_toggles(self):
        raw_wav = _synth_vocal_test_wav()
        proc = AudioProcessor()

        bypassed, meta_off = proc.process(raw_wav, {"enabled": False})
        self.assertEqual(bypassed, raw_wav)
        self.assertFalse(meta_off["dsp_enabled"])

        minimal, meta_min = proc.process(
            raw_wav,
            {
                "enabled": True,
                "pitch": 0.0,
                "speed": 1.0,
                "bass": 1.0,
                "metallic_resonance": 0.0,
                "distortion": 0.0,
                "compression": False,
                "noise_reduction": False,
                "normalize": True,
                "sentence_pause_ms": 0,
            },
        )
        self.assertNotIn("metallic_resonance", meta_min["stages_applied"])
        self.assertNotIn("compression", meta_min["stages_applied"])
        self.assertNotIn("soft_saturation", meta_min["stages_applied"])
        self.assertTrue(minimal.startswith(b"RIFF"))


class TestHybridRoutingAndFallback(unittest.TestCase):
    def _make_manager(self, tmpdir: str, offline: BaseTTSProvider, cloud: BaseTTSProvider,
                      veronica: BaseTTSProvider) -> VoiceManager:
        store = VoiceConfigStore(Path(tmpdir) / "voice_config.json")
        mgr = VoiceManager(config_store=store)
        mgr.offline_provider = offline  # type: ignore[assignment]
        mgr.cloud_provider = cloud  # type: ignore[assignment]
        mgr.veronica_provider = veronica  # type: ignore[assignment]
        mgr.providers = {"offline": offline, "cloud": cloud, "veronica": veronica}
        mgr.router = TTSRouter(mgr.providers)
        return mgr

    def test_veronica_profile_preserves_legacy_engine_untouched(self):
        raw_veronica = _synth_vocal_test_wav(f0_hz=210.0)
        with tempfile.TemporaryDirectory() as tmpdir:
            offline = StubProvider("offline")
            cloud = StubProvider("cloud")
            veronica = StubProvider("veronica", wav_bytes=raw_veronica, gender="female")
            mgr = self._make_manager(tmpdir, offline, cloud, veronica)

            wav, meta = mgr.synthesize_sync("VERONICA online.")
            self.assertEqual(meta["profile"], "VERONICA")
            self.assertEqual(meta["provider"], "veronica")
            self.assertFalse(meta["dsp"]["dsp_enabled"])
            self.assertEqual(wav, raw_veronica)
            self.assertEqual(offline.calls, 0)
            self.assertEqual(cloud.calls, 0)

    def test_cloud_failure_triggers_offline_fallback(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            offline = StubProvider("offline", gender="male")
            cloud = StubProvider("cloud", fail_reason="rate_limit")
            veronica = StubProvider("veronica")
            mgr = self._make_manager(tmpdir, offline, cloud, veronica)
            mgr.update_config({
                "active_profile": "ULTRON",
                "tts_mode": "hybrid",
                "preferred_provider": "cloud",
            })

            wav, meta = mgr.synthesize_sync("All systems operational.")
            self.assertEqual(meta["profile"], "ULTRON")
            self.assertEqual(meta["primary_provider"], "cloud")
            self.assertEqual(meta["provider"], "offline")
            self.assertTrue(meta["fallback_used"])
            self.assertEqual(cloud.calls, 1)
            self.assertEqual(offline.calls, 1)
            self.assertEqual(veronica.calls, 0)
            self.assertTrue(wav.startswith(b"RIFF"))

    def test_offline_failure_triggers_veronica_fallback(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            offline = StubProvider("offline", fail_reason="missing_dependency")
            cloud = StubProvider("cloud", fail_reason="network_error")
            veronica = StubProvider("veronica", gender="male")
            mgr = self._make_manager(tmpdir, offline, cloud, veronica)
            mgr.update_config({
                "active_profile": "ULTRON",
                "tts_mode": "hybrid",
                "preferred_provider": "cloud",
            })

            wav, meta = mgr.synthesize_sync("Fallback test.")
            self.assertEqual(meta["provider"], "veronica")
            self.assertTrue(meta["fallback_used"])
            self.assertEqual(meta["attempted_providers"], ["cloud", "offline", "veronica"])
            self.assertTrue(wav.startswith(b"RIFF"))

    def test_offline_mode_never_calls_cloud(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            offline = StubProvider("offline", gender="male")
            cloud = StubProvider("cloud", gender="male")
            veronica = StubProvider("veronica")
            mgr = self._make_manager(tmpdir, offline, cloud, veronica)
            mgr.update_config({
                "active_profile": "ULTRON",
                "tts_mode": "offline",
                "preferred_provider": "cloud",
            })

            wav, meta = mgr.synthesize_sync("Running offline without internet.")
            self.assertEqual(meta["provider"], "offline")
            self.assertEqual(cloud.calls, 0)
            self.assertTrue(wav.startswith(b"RIFF"))

    def test_all_providers_fail_raises_clean_error_without_crash(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            offline = StubProvider("offline", fail_reason="no_model")
            cloud = StubProvider("cloud", fail_reason="timeout")
            veronica = StubProvider("veronica", fail_reason="missing_dependency")
            mgr = self._make_manager(tmpdir, offline, cloud, veronica)
            mgr.update_config({"active_profile": "ULTRON", "preferred_provider": "cloud"})

            with self.assertRaises(TTSRoutingError) as ctx:
                mgr.synthesize_sync("Should fail gracefully.")
            self.assertIn("All TTS providers failed", str(ctx.exception))
            self.assertEqual(len(ctx.exception.attempts), 3)


class TestProvidersAndSecurity(unittest.TestCase):
    def test_offline_provider_discovers_repo_piper_model_and_caches(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            provider = OfflineNeuralProvider(cache_dir=Path(tmpdir))
            models = provider.discover_models()
            model_ids = [m["id"] for m in models]
            self.assertIn("en_US-amy-medium.onnx", model_ids)

            # Verify caching with a real subprocess-like / python-synthesis test
            sample_wav = _synth_vocal_test_wav()
            req = TTSRequest(text="Cache verification.", profile=get_profile("ULTRON"))
            with mock.patch.object(provider, "_piper_python_available", return_value=True), \
                 mock.patch.object(provider, "_synthesize_python", return_value=(sample_wav, 22050)) as synth_mock:
                res1 = provider.synthesize(req)
                res2 = provider.synthesize(req)
                self.assertFalse(res1.cached)
                self.assertTrue(res2.cached)
                self.assertEqual(res1.audio_bytes, res2.audio_bytes)
                self.assertEqual(synth_mock.call_count, 1)

    def test_cloud_provider_reads_env_key_and_never_exposes_secret(self):
        secret = "sk-test-never-leak-this-secret-12345"
        with mock.patch.dict(os.environ, {"ELEVENLABS_API_KEY": secret}, clear=False):
            provider = CloudNeuralProvider()
            self.assertTrue(provider.is_available())
            st = provider.status()
            self.assertNotIn(secret, json.dumps(st))

            # Simulate real ElevenLabs PCM payload conversion
            pcm = b"\x00\x10\x00\xf0" * 400
            with mock.patch.object(provider, "_post_bytes", return_value=pcm):
                res = provider.synthesize(TTSRequest(text="Hello Ultron", profile=get_profile("ULTRON")))
                self.assertTrue(res.audio_bytes.startswith(b"RIFF"))
                self.assertEqual(res.voice_gender, "male")

        with mock.patch.dict(os.environ, {"ELEVENLABS_API_KEY": "", "OPENAI_API_KEY": ""}, clear=False):
            provider = CloudNeuralProvider()
            self.assertFalse(provider.is_available())
            with self.assertRaises(TTSProviderError):
                provider.synthesize(TTSRequest(text="No key", profile=get_profile("ULTRON")))


class TestExistingEcosystemCompatibility(unittest.TestCase):
    def test_top_level_voice_package_exports_and_db_sync(self):
        import veronica.config as vconfig
        import veronica.db as vdb
        import veronica.voice as vvoice

        for attr in (
            "stt_status",
            "transcribe",
            "stt_import_error",
            "tts_status",
            "synthesize",
            "voice_status",
            "SpeechError",
            "_clean_for_speech",
        ):
            self.assertTrue(hasattr(vvoice, attr), f"Missing export veronica.voice.{attr}")

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            with mock.patch.object(vconfig, "DATA_DIR", tmp_path), \
                 mock.patch.object(vconfig, "DB_PATH", tmp_path / "veronica.db"), \
                 mock.patch.object(vconfig, "DOCUMENTS_DIR", tmp_path / "docs"), \
                 mock.patch.object(vconfig, "LOGS_DIR", tmp_path / "logs"):
                vdb.init_db()
                settings = vdb.get_settings()
                self.assertEqual(settings["assistant_persona"], "ULTRON")
                self.assertEqual(settings["voice_profile"], "ULTRON")
                self.assertEqual(settings["tts_mode"], "hybrid")

                store = VoiceConfigStore(tmp_path / "voice_config.json", sync_db=True)
                store.update({"active_profile": "VERONICA", "tts_mode": "offline"})
                self.assertEqual(vdb.get_setting("voice_profile"), "VERONICA")
                self.assertEqual(vdb.get_setting("tts_mode"), "offline")

    def test_existing_voice_and_wake_modules_compile_cleanly(self):
        files = [
            VERONICA_ROOT / "jarvis_voice.py",
            VERONICA_ROOT / "wake_word.py",
            VERONICA_ROOT / "voice_input.py",
            VERONICA_ROOT / "always_on_mic.py",
            VERONICA_ROOT / "download_voice.py",
            VERONICA_ROOT / "veronica" / "routes.py",
            VERONICA_ROOT / "veronica" / "db.py",
            VERONICA_ROOT / "veronica" / "server.py",
        ]
        for path in files:
            py_compile.compile(str(path), doraise=True)

    def test_clean_for_speech_and_jarvis_voice_preserved(self):
        self.assertEqual(clean_for_speech("Hello **Sir** `code` https://example.com"), "Hello Sir code")
        spec = importlib.util.spec_from_file_location("jarvis_voice", VERONICA_ROOT / "jarvis_voice.py")
        self.assertIsNotNone(spec)
        mod = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(mod)
        emo = mod.detect_emotion("Warning! Critical security alert.")
        self.assertEqual(emo["style"], "serious")

    def test_pcm16_to_wav_valid(self):
        wav_bytes = _pcm16_to_wav(b"\x00\x00" * 1000, sample_rate=22050)
        self.assertTrue(wav_bytes.startswith(b"RIFF"))
        samples, sr = _read_wav_pcm(wav_bytes)
        self.assertEqual(sr, 22050)
        self.assertEqual(len(samples), 1000)

    def test_default_voice_config_json_and_manager_status(self):
        default_json = VERONICA_ROOT / "veronica" / "voice" / "config" / "voice_config.json"
        self.assertTrue(default_json.is_file())
        parsed = json.loads(default_json.read_text(encoding="utf-8"))
        self.assertIn(parsed["active_profile"], PROFILE_NAMES)
        self.assertIn("audio_processing", parsed)

        secret = "sk-status-secret-check-999"
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_cfg = Path(tmpdir) / "voice_config.json"
            mgr = VoiceManager(config_store=VoiceConfigStore(tmp_cfg, sync_db=False))
            with mock.patch.dict(os.environ, {"ELEVENLABS_API_KEY": secret}, clear=False):
                status = mgr.tts_status()
                self.assertEqual(status["active_profile"], "VERONICA")
                self.assertEqual(len(status["profiles"]), 4)
                self.assertIn("offline", status["providers"])
                self.assertIn("cloud", status["providers"])
                self.assertIn("veronica", status["providers"])
                self.assertTrue(status["providers"]["cloud"]["available"])
                self.assertNotIn(secret, json.dumps(status))


if __name__ == "__main__":
    unittest.main(verbosity=2)
