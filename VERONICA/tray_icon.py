"""
VERONICA / PRANORA Live System Tray Icon
Shows live active/listening/offline status directly in the Windows tray.
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pystray
from PIL import Image, ImageDraw

VERONICA_DIR = Path(__file__).resolve().parent
BASE_URL = "http://127.0.0.1:8765"
_TRAY_LOCK_SOCKET: socket.socket | None = None


def acquire_single_instance(port: int = 48766) -> bool:
    global _TRAY_LOCK_SOCKET
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
        sock.listen(1)
        _TRAY_LOCK_SOCKET = sock
        return True
    except OSError:
        try:
            sock.close()
        except Exception:
            pass
        return False


def probe_state() -> tuple[str, str]:
    """Return (status_key, tooltip_text) -> status_key in {'active','online','offline'}."""
    online = False
    listening = False
    profile = "VERONICA"
    try:
        with urllib.request.urlopen(f"{BASE_URL}/api/health", timeout=1.5) as r:
            online = r.status == 200
    except Exception:
        return "offline", "PRANORA: INACTIVE (Offline)"

    try:
        with urllib.request.urlopen(f"{BASE_URL}/api/wake/status", timeout=1.5) as r:
            wake = json.loads(r.read().decode("utf-8"))
            listening = bool(wake.get("running"))
    except Exception:
        pass

    try:
        with urllib.request.urlopen(f"{BASE_URL}/api/voice/config", timeout=1.5) as r:
            cfg = json.loads(r.read().decode("utf-8")).get("config") or {}
            profile = cfg.get("active_profile", "VERONICA")
    except Exception:
        pass

    if listening:
        return "active", f"PRANORA: ACTIVE · Listening ({profile})"
    return "online", f"PRANORA: ONLINE · Wake Paused ({profile})"


def create_icon(status_key: str = "active") -> Image.Image:
    badge_colors = {
        "active": "#3ddc97",   # green = active & listening
        "online": "#ffb454",   # amber = server online, wake off
        "offline": "#ff5d7a",  # red = inactive / offline
    }
    badge = badge_colors.get(status_key, "#3ee7ff")

    ico_path = VERONICA_DIR.parent / "Veronica-AI-Ecosystem-Emblem.ico"
    if ico_path.is_file():
        try:
            img = Image.open(ico_path).convert("RGBA").resize((64, 64))
        except Exception:
            img = None
    else:
        img = None

    if img is None:
        img = Image.new("RGBA", (64, 64), (5, 8, 19, 255))
        d = ImageDraw.Draw(img)
        d.ellipse([6, 6, 58, 58], fill="#0d1729", outline=badge, width=4)
        d.text((26, 23), "V", fill="#eaf6ff")
    else:
        d = ImageDraw.Draw(img)

    # Clear active/inactive indicator dot in bottom-right corner of the tray icon
    d.ellipse([38, 38, 62, 62], fill="#050813", outline="#050813")
    d.ellipse([41, 41, 59, 59], fill=badge)
    return img


def open_veronica(icon, item):
    desktop_dir = VERONICA_DIR / "desktop"
    electron_exe = desktop_dir / "node_modules" / "electron" / "dist" / "electron.exe"
    if electron_exe.is_file():
        subprocess.Popen([str(electron_exe), "."], cwd=str(desktop_dir))
    elif sys.platform == "win32":
        os.startfile(f"{BASE_URL}/")  # type: ignore[attr-defined]


def open_floating_widget(icon, item):
    widget_py = VERONICA_DIR / "status_widget.py"
    if widget_py.is_file():
        subprocess.Popen([sys.executable, str(widget_py)], cwd=str(VERONICA_DIR))


def start_backend(icon, item):
    vbs = VERONICA_DIR / "start-veronica-silent.vbs"
    if sys.platform == "win32" and vbs.is_file():
        subprocess.Popen(["wscript.exe", str(vbs), "--startup"], cwd=str(VERONICA_DIR))


def _post_json(path: str, payload: dict):
    req = urllib.request.Request(
        f"{BASE_URL}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5):
            pass
    except Exception:
        pass


def wake_now(icon, item):
    _post_json("/api/wake/trigger", {"speak_reply": True})


def use_ultron(icon, item):
    _post_json("/api/voice/profile", {"profile": "ULTRON"})


def use_veronica(icon, item):
    _post_json("/api/voice/profile", {"profile": "VERONICA"})


def quit_veronica(icon, item):
    icon.stop()


def run_tray():
    initial_key, initial_tip = probe_state()
    icon = pystray.Icon(
        "VERONICA",
        create_icon(initial_key),
        initial_tip,
        menu=pystray.Menu(
            pystray.MenuItem("Open VERONICA", open_veronica, default=True),
            pystray.MenuItem("Show Floating Status Icon", open_floating_widget),
            pystray.MenuItem("Wake / Speak Now", wake_now),
            pystray.MenuItem("Start Server (if offline)", start_backend),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Voice: ULTRON", use_ultron),
            pystray.MenuItem("Voice: VERONICA", use_veronica),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit Tray", quit_veronica),
        ),
    )

    def monitor_loop():
        last_key = initial_key
        last_tip = initial_tip
        while icon.visible:
            time.sleep(3)
            key, tip = probe_state()
            if key != last_key:
                icon.icon = create_icon(key)
                last_key = key
            if tip != last_tip:
                icon.title = tip
                last_tip = tip

    threading.Thread(target=monitor_loop, daemon=True).start()
    print("[Tray] PRANORA live status tray icon started")
    icon.run()


if __name__ == "__main__":
    if acquire_single_instance():
        run_tray()
