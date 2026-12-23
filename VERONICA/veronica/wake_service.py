"""Always-on background wake-word & voice-command service for PRANORA / VERONICA.

Continuously monitors microphone audio (when enabled and dependencies are
installed), detects wake words ("Veronica", "Hey Veronica", "Ultron",
"Hey Ultron", "Pranora"), brings the assistant window to focus, executes
PC-control or LLM commands, and responds using the active voice profile.
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any

from . import config, db, pc_control, persona, voice

logger = logging.getLogger("veronica.wake")

DEFAULT_WAKE_WORDS = [
    "veronica",
    "hey veronica",
    "hi veronica",
    "ok veronica",
    "ultron",
    "hey ultron",
    "hi ultron",
    "pranora",
    "hey pranora",
]

SAMPLE_RATE = 16000
CHUNK_SECONDS = 2.0
RMS_SPEECH_THRESHOLD = 0.014


def match_wake_word(transcript: str, wake_words: list[str] | None = None) -> tuple[str | None, str]:
    """Return (matched_wake_word, remaining_command_text) if wake word appears."""
    raw = (transcript or "").strip()
    if not raw:
        return None, ""
    lower = raw.lower()
    candidates = sorted(
        [w.strip().lower() for w in (wake_words or DEFAULT_WAKE_WORDS) if w and w.strip()],
        key=len,
        reverse=True,
    )
    for phrase in candidates:
        pattern = r"\b" + re.escape(phrase) + r"\b"
        m = re.search(pattern, lower)
        if m:
            trailing = raw[m.end() :].strip(" ,.:;!?-")
            return phrase, trailing
    return None, ""


def _bring_ui_to_front() -> None:
    """Bring Electron desktop window or open the web UI when woken up."""
    if sys.platform != "win32":
        return
    try:
        probe = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq electron.exe"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if "electron.exe" in (probe.stdout or "").lower():
            subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-WindowStyle",
                    "Hidden",
                    "-Command",
                    "(New-Object -ComObject WScript.Shell).AppActivate('VERONICA')",
                ],
                capture_output=True,
                timeout=3,
            )
            return
        electron_exe = config.BASE_DIR / "desktop" / "node_modules" / "electron" / "dist" / "electron.exe"
        if electron_exe.is_file():
            subprocess.Popen([str(electron_exe), "."], cwd=str(config.BASE_DIR / "desktop"))
        else:
            os.startfile(f"http://{config.HOST}:{config.PORT}/")  # type: ignore[attr-defined]
    except Exception as exc:
        logger.debug("Wake UI focus skipped: %s", exc)


def _play_wav_local(wav_bytes: bytes) -> None:
    """Play synthesized WAV bytes on the local speaker."""
    try:
        import numpy as np  # type: ignore
        import sounddevice as sd  # type: ignore

        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            sr = wf.getframerate()
            frames = wf.readframes(wf.getnframes())
            audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        sd.play(audio, sr)
        sd.wait()
        return
    except Exception:
        pass

    if sys.platform == "win32":
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".wav")
        try:
            tmp.write(wav_bytes)
            tmp.close()
            import winsound  # type: ignore

            winsound.PlaySound(tmp.name, winsound.SND_FILENAME)
        except Exception as exc:
            logger.debug("winsound playback failed: %s", exc)
        finally:
            try:
                os.unlink(tmp.name)
            except OSError:
                pass


class WakeWordService:
    """Background wake-word detector and hands-free command executor."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._speaking = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._input_cfg: tuple[int | None, int] | None = None
        self._state: dict[str, Any] = {
            "enabled": False,
            "running": False,
            "state": "stopped",
            "available": False,
            "error": None,
            "wake_words": list(DEFAULT_WAKE_WORDS),
            "last_heard": None,
            "last_wake_word": None,
            "last_wake_at": None,
            "last_command": None,
            "last_response": None,
            "detections": 0,
        }

    @staticmethod
    def hardware_check() -> tuple[bool, str | None]:
        stt_err = voice.stt_import_error()
        if stt_err:
            return False, stt_err
        try:
            import sounddevice as sd  # noqa: F401
        except Exception as exc:
            return False, f"sounddevice is not installed: {exc}"
        try:
            import sounddevice as sd

            devices = sd.query_devices()
            has_input = any((d.get("max_input_channels") or 0) > 0 for d in devices)
            if not has_input:
                return False, "No microphone input device detected."
        except Exception as exc:
            return False, f"Microphone check failed: {exc}"
        return True, None

    def status(self) -> dict[str, Any]:
        avail, err = self.hardware_check()
        with self._lock:
            snap = dict(self._state)
        snap["available"] = avail
        if not avail and not snap["running"]:
            snap["error"] = err
        return snap

    def start(self, loop: asyncio.AbstractEventLoop | None = None) -> dict[str, Any]:
        if loop is not None:
            self._loop = loop
        settings = db.get_settings()
        enabled = bool(settings.get("wake_word_enabled", True))
        wake_words = settings.get("wake_words") or DEFAULT_WAKE_WORDS
        if isinstance(wake_words, list) and wake_words:
            self._state["wake_words"] = [str(w).strip().lower() for w in wake_words if str(w).strip()]

        with self._lock:
            self._state["enabled"] = enabled
            if not enabled:
                self._state["state"] = "disabled"
                return self.status()
            avail, err = self.hardware_check()
            if not avail:
                self._state["state"] = "unavailable"
                self._state["error"] = err
                return self.status()
            if self._thread and self._thread.is_alive():
                return self.status()
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run_loop, name="veronica-wake", daemon=True)
            self._thread.start()
            self._state["running"] = True
            self._state["state"] = "listening"
            self._state["error"] = None
        return self.status()

    def stop(self) -> dict[str, Any]:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.5)
        with self._lock:
            self._thread = None
            self._state["running"] = False
            self._state["state"] = "stopped"
        return self.status()

    def _speak_sync(self, text: str) -> None:
        if not text:
            return
        with self._lock:
            self._speaking = True
            self._state["state"] = "speaking"
        try:
            wav_bytes, _ = voice.get_voice_manager().synthesize_sync(text)
            _play_wav_local(wav_bytes)
        except Exception as exc:
            logger.warning("Wake voice reply failed: %s", exc)
        finally:
            with self._lock:
                self._speaking = False
                if self._state.get("running"):
                    self._state["state"] = "listening"

    def _resolve_input_config(self) -> tuple[int | None, int]:
        """Find a Windows/Linux input (device_id, samplerate) that opens without MME -9999."""
        if self._input_cfg is not None:
            return self._input_cfg
        import sounddevice as sd  # type: ignore

        candidates: list[tuple[int | None, int]] = []
        try:
            default_in = sd.default.device[0] if sd.default.device else None
            if default_in is not None and int(default_in) >= 0:
                info = sd.query_devices(int(default_in))
                native_sr = int(round(float(info.get("default_samplerate") or 44100)))
                candidates.append((int(default_in), 16000))
                if native_sr != 16000:
                    candidates.append((int(default_in), native_sr))
                candidates.append((int(default_in), 44100))
                candidates.append((int(default_in), 48000))
        except Exception:
            pass

        try:
            hostapis = sd.query_hostapis()
            # Prefer WASAPI / DirectSound before MME on Windows if default MME failed
            preferred_api_order = ["wasapi", "directsound", "mme", "alsa", "pulse"]
            devices = list(enumerate(sd.query_devices()))

            def api_rank(dev_tuple) -> int:
                idx_api = int(dev_tuple[1].get("hostapi", 0))
                api_name = str(hostapis[idx_api].get("name", "")).lower() if idx_api < len(hostapis) else ""
                for rank, key in enumerate(preferred_api_order):
                    if key in api_name:
                        return rank
                return len(preferred_api_order)

            devices.sort(key=api_rank)
            for dev_id, dev in devices:
                if int(dev.get("max_input_channels") or 0) <= 0:
                    continue
                native_sr = int(round(float(dev.get("default_samplerate") or 44100)))
                for sr in (16000, native_sr, 44100, 48000):
                    pair = (dev_id, sr)
                    if pair not in candidates:
                        candidates.append(pair)
        except Exception:
            pass

        if not candidates:
            candidates.append((None, 16000))

        for dev_id, sr in candidates:
            try:
                with sd.InputStream(device=dev_id, samplerate=sr, channels=1, dtype="float32"):
                    self._input_cfg = (dev_id, sr)
                    logger.info("Wake microphone opened: device=%s samplerate=%s", dev_id, sr)
                    return self._input_cfg
            except Exception:
                continue

        raise RuntimeError(
            "No usable microphone input stream could be opened (Windows privacy or audio driver blocked input)."
        )

    @staticmethod
    def _resample_to_16k(audio_1d, src_sr: int):
        import numpy as np  # type: ignore

        if src_sr == SAMPLE_RATE or len(audio_1d) < 2:
            return audio_1d
        target_len = max(1, int(round(len(audio_1d) * SAMPLE_RATE / src_sr)))
        x_old = np.linspace(0.0, 1.0, len(audio_1d), endpoint=False)
        x_new = np.linspace(0.0, 1.0, target_len, endpoint=False)
        return np.interp(x_new, x_old, audio_1d).astype(np.float32)

    def _record_chunk(self, seconds: float) -> bytes | None:
        import numpy as np  # type: ignore
        import sounddevice as sd  # type: ignore

        dev_id, sr = self._resolve_input_config()
        total_frames = int(round(seconds * sr))
        step_frames = max(256, int(round(0.15 * sr)))
        collected: list[Any] = []
        try:
            with sd.InputStream(device=dev_id, samplerate=sr, channels=1, dtype="float32") as stream:
                frames_read = 0
                while frames_read < total_frames:
                    if self._stop_event.is_set() or self._speaking:
                        return None
                    to_read = min(step_frames, total_frames - frames_read)
                    data, _overflow = stream.read(to_read)
                    collected.append(data.copy())
                    frames_read += to_read
        except Exception:
            # Force re-probe next cycle in case device changed
            self._input_cfg = None
            raise

        if self._stop_event.is_set() or self._speaking or not collected:
            return None
        mono = np.concatenate(collected, axis=0).reshape(-1)
        rms = float(np.sqrt(np.mean(mono ** 2)))
        if rms < RMS_SPEECH_THRESHOLD:
            return None
        mono_16k = self._resample_to_16k(mono, sr)
        pcm = (np.clip(mono_16k, -1.0, 1.0) * 32767.0).astype("<i2")
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(pcm.tobytes())
        return buf.getvalue()

    def _transcribe_wav_sync(self, wav_bytes: bytes) -> str:
        from .voice.stt import _transcribe_sync

        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".wav", dir=tempfile.gettempdir())
        try:
            tmp.write(wav_bytes)
            tmp.close()
            res = _transcribe_sync(tmp.name, config.WHISPER_MODEL, "en")
            return (res.get("text") or "").strip()
        finally:
            try:
                os.unlink(tmp.name)
            except OSError:
                pass

    def handle_command(self, command_text: str, *, speak_reply: bool = True) -> dict[str, Any]:
        """Execute a woken voice command via PC control or the active LLM."""
        cmd = (command_text or "").strip()
        if not cmd:
            return {"ok": False, "command": "", "reply": "No command heard."}

        with self._lock:
            self._state["state"] = "processing"
            self._state["last_command"] = cmd

        settings = db.get_settings()
        reply = ""
        source = "llm"

        if settings.get("pc_control_enabled", True):
            action, args = pc_control.detect_pc_command(cmd)
            if action:
                res = pc_control.execute_pc_command(action, args)
                reply = res.get("result") or "Done."
                source = f"pc_control:{action}"

        if not reply:
            from . import providers

            provider = str(settings.get("active_provider") or config.DEFAULT_PROVIDER)
            model = str(settings.get("active_model") or config.DEFAULT_MODEL)
            temp = float(settings.get("temperature") or 0.7)
            messages = [
                {"role": "system", "content": persona.system_prompt()},
                {"role": "user", "content": cmd},
            ]
            try:
                if self._loop and self._loop.is_running():
                    fut = asyncio.run_coroutine_threadsafe(
                        providers.complete(provider, model, messages, temp), self._loop
                    )
                    out = fut.result(timeout=45)
                else:
                    out = asyncio.run(providers.complete(provider, model, messages, temp))
                reply = (out.get("text") or "").strip() or "I could not generate a response."
            except Exception as exc:
                reply = f"Command failed: {exc}"

        with self._lock:
            self._state["last_response"] = reply
            if self._state.get("running"):
                self._state["state"] = "listening"

        if speak_reply and reply:
            self._speak_sync(reply)

        return {"ok": True, "command": cmd, "reply": reply, "source": source}

    def trigger_wake(self, command_text: str | None = None, *, speak_reply: bool = True) -> dict[str, Any]:
        """Manually or verbally wake up the assistant."""
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%S")
        with self._lock:
            self._state["state"] = "awake"
            self._state["last_wake_at"] = now_iso
            self._state["detections"] = int(self._state.get("detections") or 0) + 1

        if db.get_setting("wake_open_ui", True):
            _bring_ui_to_front()

        if command_text and command_text.strip():
            return self.handle_command(command_text.strip(), speak_reply=speak_reply)

        active_p = persona.active_persona()
        ack = persona.wake_ack(active_p)
        if speak_reply:
            self._speak_sync(ack)
        return {"ok": True, "awake": True, "reply": ack, "profile": active_p}

    def _run_loop(self) -> None:
        logger.info("Always-on wake word listener started for: %s", self._state["wake_words"])
        while not self._stop_event.is_set():
            try:
                if self._speaking:
                    time.sleep(0.15)
                    continue
                wav_bytes = self._record_chunk(CHUNK_SECONDS)
                if not wav_bytes:
                    continue
                heard = self._transcribe_wav_sync(wav_bytes)
                if not heard:
                    continue
                with self._lock:
                    self._state["last_heard"] = heard
                matched, trailing = match_wake_word(heard, self._state.get("wake_words"))
                if not matched:
                    continue

                logger.info("Wake word '%s' detected in '%s'", matched, heard)
                with self._lock:
                    self._state["last_wake_word"] = matched
                if trailing:
                    self.trigger_wake(trailing, speak_reply=True)
                else:
                    self.trigger_wake(None, speak_reply=True)
                    # Listen for follow-up command right after waking up
                    follow_wav = self._record_chunk(4.5)
                    if follow_wav:
                        follow_cmd = self._transcribe_wav_sync(follow_wav)
                        if follow_cmd:
                            self.handle_command(follow_cmd, speak_reply=True)
                time.sleep(0.4)
            except Exception as exc:
                logger.warning("Wake loop error: %s", exc)
                with self._lock:
                    self._state["error"] = str(exc)
                time.sleep(5.0)


_service: WakeWordService | None = None


def get_wake_service() -> WakeWordService:
    global _service
    if _service is None:
        _service = WakeWordService()
    return _service
