"""
Global wake word listener - runs in background for PRANORA / VERONICA / ULTRON.
Listens for "Veronica", "Hey Veronica", "Ultron", "Hey Ultron", or "Pranora"
and wakes up the unified assistant or triggers voice command execution.
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time

import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel

WAKE_WORDS = [
    "veronica", "hey veronica", "hi veronica", "ok veronica",
    "ultron", "hey ultron", "hi ultron",
    "pranora", "hey pranora",
]
SAMPLE_RATE = 16000
CHUNK_DURATION = 2.0
THRESHOLD = 300
VERONICA_DIR = Path(__file__).resolve().parent

model = None


def load_model():
    global model
    if model is None:
        print("[Wake] Loading Whisper tiny model...")
        model = WhisperModel("tiny", device="cpu", compute_type="int8")
        print("[Wake] Model ready - listening for VERONICA / ULTRON / PRANORA...")
    return model


def is_app_open() -> bool:
    if sys.platform != "win32":
        return False
    result = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq electron.exe"],
        capture_output=True, text=True,
    )
    return "electron.exe" in (result.stdout or "").lower()


def wake_assistant(trailing_command: str = ""):
    """Wake the unified server (via /api/wake/trigger) or launch desktop UI."""
    try:
        import urllib.request
        import json

        req = urllib.request.Request(
            "http://127.0.0.1:8765/api/wake/trigger",
            data=json.dumps({"command": trailing_command or None, "speak_reply": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10):
            return
    except Exception:
        pass

    desktop_dir = VERONICA_DIR / "desktop"
    electron_exe = desktop_dir / "node_modules" / "electron" / "dist" / "electron.exe"
    if not is_app_open() and electron_exe.is_file():
        subprocess.Popen([str(electron_exe), "."], cwd=str(desktop_dir))
    elif sys.platform == "win32":
        os.startfile("http://127.0.0.1:8765/")  # type: ignore[attr-defined]


def listen_loop():
    load_model()
    print("[Wake] Global wake word listener started")
    print("[Wake] Say 'Veronica' or 'Ultron' to wake the assistant")

    while True:
        try:
            audio = sd.rec(
                int(CHUNK_DURATION * SAMPLE_RATE),
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="int16",
            )
            sd.wait()

            if abs(audio).max() < THRESHOLD:
                continue

            import scipy.io.wavfile as wav

            tmp = os.path.join(tempfile.gettempdir(), "veronica_wake.wav")
            wav.write(tmp, SAMPLE_RATE, audio)

            segments, _ = model.transcribe(tmp, language="en")
            text = " ".join(s.text for s in segments).strip().lower()

            if text:
                print(f"[Wake] Heard: {text}")

            matched = next((w for w in sorted(WAKE_WORDS, key=len, reverse=True) if w in text), None)
            if matched:
                trailing = text.split(matched, 1)[-1].strip(" ,.!?")
                print(f"[Wake] WAKE WORD DETECTED ({matched}): {text}")
                wake_assistant(trailing)
                time.sleep(2.5)
        except Exception as e:
            print(f"[Wake] Error: {e}")
            time.sleep(1)


if __name__ == "__main__":
    listen_loop()
