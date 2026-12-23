"""Small always-on-top Windows status icon widget for PRANORA / VERONICA.

Displays a compact draggable pill in the bottom-right corner of the screen
showing whether the assistant is ACTIVE (green), ONLINE/STANDBY (amber), or
INACTIVE/OFFLINE (red). Left-click opens/wakes VERONICA; right-click opens
quick actions. Uses Python's built-in tkinter (no extra dependencies).
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import tkinter as tk
import urllib.request
from pathlib import Path

VERONICA_DIR = Path(__file__).resolve().parent
BASE_URL = "http://127.0.0.1:8765"
_INSTANCE_LOCK_SOCKET: socket.socket | None = None


def acquire_single_instance(port: int = 48765) -> bool:
    """Ensure only one status_widget instance runs at a time."""
    global _INSTANCE_LOCK_SOCKET
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
        sock.listen(1)
        _INSTANCE_LOCK_SOCKET = sock
        return True
    except OSError:
        try:
            sock.close()
        except Exception:
            pass
        return False


def probe_status() -> dict:
    """Query backend health, wake-word, and active voice profile."""
    state = {
        "online": False,
        "listening": False,
        "profile": "VERONICA",
        "label": "INACTIVE",
        "color": "#ff5d7a",   # rose/red = inactive
        "ring": "#5c1d2b",
    }
    try:
        with urllib.request.urlopen(f"{BASE_URL}/api/health", timeout=1.5) as r:
            if r.status == 200:
                state["online"] = True
    except Exception:
        return state

    try:
        with urllib.request.urlopen(f"{BASE_URL}/api/wake/status", timeout=1.5) as r:
            wake = json.loads(r.read().decode("utf-8"))
            state["listening"] = bool(wake.get("running"))
    except Exception:
        pass

    try:
        with urllib.request.urlopen(f"{BASE_URL}/api/voice/config", timeout=1.5) as r:
            cfg = json.loads(r.read().decode("utf-8")).get("config") or {}
            state["profile"] = cfg.get("active_profile", "VERONICA")
    except Exception:
        pass

    if state["listening"]:
        state["label"] = f"ACTIVE · {state['profile']}"
        state["color"] = "#3ddc97"  # green = active & listening
        state["ring"] = "#14533b"
    else:
        state["label"] = f"ONLINE · {state['profile']}"
        state["color"] = "#ffb454"  # amber = online, wake paused
        state["ring"] = "#5c3f14"
    return state


def open_assistant() -> None:
    desktop_dir = VERONICA_DIR / "desktop"
    electron_exe = desktop_dir / "node_modules" / "electron" / "dist" / "electron.exe"
    if electron_exe.is_file():
        subprocess.Popen([str(electron_exe), "."], cwd=str(desktop_dir))
    elif sys.platform == "win32":
        os.startfile(f"{BASE_URL}/")  # type: ignore[attr-defined]


def start_server_background() -> None:
    vbs = VERONICA_DIR / "start-veronica-silent.vbs"
    if sys.platform == "win32" and vbs.is_file():
        subprocess.Popen(["wscript.exe", str(vbs), "--startup"], cwd=str(VERONICA_DIR))
    else:
        subprocess.Popen([sys.executable, "-m", "veronica.server"], cwd=str(VERONICA_DIR))


def post_json(path: str, payload: dict) -> None:
    try:
        req = urllib.request.Request(
            f"{BASE_URL}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=4):
            pass
    except Exception:
        pass


class StatusWidget:
    def __init__(self) -> None:
        if sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
        self.root = tk.Tk()
        self.root.title("PRANORA Status")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        try:
            self.root.attributes("-alpha", 0.94)
        except Exception:
            pass
        self.root.configure(bg="#080e1c")

        self.width = 190
        self.height = 38
        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(16, sw - self.width - 32)
        y = max(16, sh - self.height - 76)
        self.root.geometry(f"{self.width}x{self.height}+{x}+{y}")

        self.canvas = tk.Canvas(
            self.root,
            width=self.width,
            height=self.height,
            bg="#080e1c",
            highlightthickness=1,
            highlightbackground="#253b63",
            cursor="hand2",
        )
        self.canvas.pack(fill="both", expand=True)

        self.ring_id = self.canvas.create_oval(8, 10, 26, 28, fill="#5c1d2b", outline="")
        self.dot_id = self.canvas.create_oval(12, 14, 22, 24, fill="#ff5d7a", outline="")
        self.text_id = self.canvas.create_text(
            34,
            19,
            anchor="w",
            text="INACTIVE",
            fill="#e9f2ff",
            font=("Segoe UI", 9, "bold"),
        )

        self._drag_x = 0
        self._drag_y = 0
        self._moved = False
        self._latest = probe_status()

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Button-3>", self._on_right_click)

        self.menu = tk.Menu(self.root, tearoff=0, bg="#0d1729", fg="#e9f2ff")
        self.menu.add_command(label="Open VERONICA", command=open_assistant)
        self.menu.add_command(label="Wake / Speak Test", command=lambda: threading.Thread(
            target=post_json, args=("/api/wake/trigger", {"speak_reply": True}), daemon=True
        ).start())
        self.menu.add_separator()
        self.menu.add_command(label="Voice: ULTRON", command=lambda: threading.Thread(
            target=post_json, args=("/api/voice/profile", {"profile": "ULTRON"}), daemon=True
        ).start())
        self.menu.add_command(label="Voice: VERONICA", command=lambda: threading.Thread(
            target=post_json, args=("/api/voice/profile", {"profile": "VERONICA"}), daemon=True
        ).start())
        self.menu.add_separator()
        self.menu.add_command(label="Start Server (if offline)", command=start_server_background)
        self.menu.add_command(label="Hide Status Icon", command=self.root.destroy)

        self._schedule_poll()

    def _on_press(self, event) -> None:
        self._drag_x = event.x
        self._drag_y = event.y
        self._moved = False

    def _on_drag(self, event) -> None:
        dx = event.x - self._drag_x
        dy = event.y - self._drag_y
        if abs(dx) > 3 or abs(dy) > 3:
            self._moved = True
        nx = self.root.winfo_x() + dx
        ny = self.root.winfo_y() + dy
        self.root.geometry(f"+{nx}+{ny}")

    def _on_release(self, _event) -> None:
        if self._moved:
            return
        if self._latest.get("online"):
            open_assistant()
        else:
            start_server_background()

    def _on_right_click(self, event) -> None:
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    def _fit_width(self) -> None:
        bbox = self.canvas.bbox(self.text_id)
        if not bbox:
            return
        needed = max(130, int(bbox[2]) + 16)
        if abs(needed - self.width) > 4:
            self.width = needed
            self.canvas.config(width=needed)
            cur_x = self.root.winfo_x()
            cur_y = self.root.winfo_y()
            sw = self.root.winfo_screenwidth()
            if cur_x + needed > sw - 12:
                cur_x = max(12, sw - needed - 24)
            self.root.geometry(f"{needed}x{self.height}+{cur_x}+{cur_y}")

    def _apply_status(self, st: dict) -> None:
        self._latest = st
        self.canvas.itemconfig(self.ring_id, fill=st["ring"])
        self.canvas.itemconfig(self.dot_id, fill=st["color"])
        self.canvas.itemconfig(self.text_id, text=st["label"])
        border = "#3ddc97" if st["listening"] else ("#ffb454" if st["online"] else "#ff5d7a")
        self.canvas.config(highlightbackground=border)
        self._fit_width()

    def _schedule_poll(self) -> None:
        def worker() -> None:
            st = probe_status()
            try:
                self.root.after(0, self._apply_status, st)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(3000, self._schedule_poll)

    def run(self) -> None:
        self._apply_status(self._latest)
        self.root.mainloop()


if __name__ == "__main__":
    if acquire_single_instance():
        StatusWidget().run()
