"""
Setup utility: download Piper neural voice models for VERONICA & ULTRON.

Run from PRANORA/VERONICA:
    python download_voice.py            # downloads both VERONICA & ULTRON voices
    python download_voice.py --ultron   # downloads ULTRON deep male voice (en_US-ryan-medium)
    python download_voice.py --veronica # downloads VERONICA voice (en_US-amy-medium)
"""
from __future__ import annotations

import argparse
import os
import urllib.request

VOICE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "piper_voice")

MODELS = {
    "veronica": {
        "base": "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/amy/medium",
        "files": ("en_US-amy-medium.onnx", "en_US-amy-medium.onnx.json"),
    },
    "ultron": {
        "base": "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/ryan/medium",
        "files": ("en_US-ryan-medium.onnx", "en_US-ryan-medium.onnx.json"),
    },
}


def download_pack(key: str) -> None:
    pack = MODELS[key]
    base = pack["base"]
    os.makedirs(VOICE_DIR, exist_ok=True)
    for name in pack["files"]:
        dest = os.path.join(VOICE_DIR, name)
        if os.path.exists(dest):
            print(f"[Voice] Already have {name}")
            continue
        url = f"{base}/{name}"
        print(f"[Voice] Downloading {name} ({'~60MB' if name.endswith('.onnx') else 'config'})...")
        urllib.request.urlretrieve(url, dest)
        print(f"[Voice] Saved -> {dest}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Download Piper neural voice models for PRANORA.")
    parser.add_argument("--veronica", action="store_true", help="Download VERONICA voice (en_US-amy-medium)")
    parser.add_argument("--ultron", action="store_true", help="Download ULTRON deep male voice (en_US-ryan-medium)")
    args = parser.parse_args()

    targets = []
    if args.veronica:
        targets.append("veronica")
    if args.ultron:
        targets.append("ultron")
    if not targets:
        targets = ["veronica", "ultron"]

    for target in targets:
        download_pack(target)
    print("[Voice] Done! Offline neural voice models are ready in:", VOICE_DIR)


if __name__ == "__main__":
    main()
