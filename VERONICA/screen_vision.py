"""
VERONICA Always-On Screen Vision
Sees everything on screen in real-time
"""
import threading
import time
import pyautogui
from PIL import Image
import pytesseract
import base64
import io
import json
from pathlib import Path
from datetime import datetime

pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

DATA_DIR = Path("D:/jarvis-agent/agent/data")
VISION_FILE = DATA_DIR / "screen_state.json"

# Current screen state
screen_state = {
    "text": "",
    "active_window": "",
    "screenshot_b64": "",
    "last_update": "",
    "apps_visible": []
}

def get_active_window() -> str:
    """Get currently active window title."""
    try:
        import subprocess
        r = subprocess.run(
            ["powershell", "-Command",
             "(Get-Process | Where-Object {$_.MainWindowTitle} | "
             "Sort-Object CPU -Descending | Select-Object -First 1).MainWindowTitle"],
            capture_output=True, text=True
        )
        return r.stdout.strip()
    except:
        return "Unknown"

def get_all_open_apps() -> list:
    """Get all open application windows."""
    try:
        import subprocess
        r = subprocess.run(
            ["powershell", "-Command",
             "Get-Process | Where-Object {$_.MainWindowTitle -ne ''} "
             "| Select-Object -ExpandProperty MainWindowTitle"],
            capture_output=True, text=True
        )
        apps = [a.strip() for a in r.stdout.strip().splitlines() if a.strip()]
        return apps[:10]
    except:
        return []

def capture_screen() -> tuple:
    """Capture screenshot and extract text."""
    try:
        # Take screenshot
        screenshot = pyautogui.screenshot()

        # Convert to base64 for storage
        buffer = io.BytesIO()
        screenshot.save(buffer, format='JPEG', quality=50)
        b64 = base64.b64encode(buffer.getvalue()).decode()

        # Extract text using OCR
        text = pytesseract.image_to_string(screenshot)
        text = ' '.join(text.split())[:1000]

        return screenshot, text, b64
    except Exception as e:
        print(f"[Vision] Capture error: {e}")
        return None, "", ""

def vision_loop(interval: int = 5):
    """Continuously capture and analyze screen."""
    global screen_state
    print("[Vision] Always-on screen vision started")

    while True:
        try:
            screenshot, text, b64 = capture_screen()
            active = get_active_window()
            apps = get_all_open_apps()

            screen_state = {
                "text": text,
                "active_window": active,
                "screenshot_b64": b64,
                "last_update": datetime.now().isoformat(),
                "apps_visible": apps
            }

            # Save state
            VISION_FILE.write_text(json.dumps({
                "text": text,
                "active_window": active,
                "apps_visible": apps,
                "last_update": screen_state["last_update"]
            }, indent=2))

            print(f"[Vision] Seeing: {active} | "
                 f"Text: {text[:50]}...")

        except Exception as e:
            print(f"[Vision] Error: {e}")

        time.sleep(interval)

def get_screen_state() -> dict:
    """Get current screen state."""
    return screen_state

def get_screen_text() -> str:
    """Get text visible on screen."""
    return screen_state.get("text", "")

def get_active_app() -> str:
    """Get currently active app."""
    return screen_state.get("active_window", "")

def what_do_you_see() -> str:
    """VERONICA describes what she sees on screen."""
    state = screen_state
    active = state.get("active_window", "Nothing")
    apps = state.get("apps_visible", [])
    text = state.get("text", "")[:200]

    desc = f"I can see your screen, Sir.\n"
    desc += f"Active window: {active}\n"
    if apps:
        desc += f"Open apps: {', '.join(apps[:5])}\n"
    if text:
        desc += f"Visible text: {text[:150]}..."
    return desc

def start(interval: int = 5):
    """Start always-on screen vision."""
    t = threading.Thread(
        target=vision_loop,
        args=(interval,),
        daemon=True
    )
    t.start()
    print("[Vision] Screen vision active")
    return t

if __name__ == "__main__":
    start()
    import time as _t
    _t.sleep(10)
    print(what_do_you_see())