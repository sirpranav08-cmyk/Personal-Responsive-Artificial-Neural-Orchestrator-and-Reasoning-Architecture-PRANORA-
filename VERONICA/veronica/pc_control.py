"""Full PC Control & System Automation engine for PRANORA / VERONICA.

Integrates desktop, window, input, file, process, media, browser, and system
power controls into the unified server, chat pipeline, and wake-word listener.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import config

IS_WINDOWS = sys.platform == "win32"

BLOCKED_SHELL_PATTERNS = (
    "rm -rf /",
    "rm -rf /*",
    "format c:",
    "format d:",
    "del /f /s /q c:\\",
    "rmdir /s /q c:\\",
    "mkfs.",
    ":(){:|:&};:",
)

APP_ALIASES: dict[str, str] = {
    "chrome": "chrome",
    "google chrome": "chrome",
    "browser": "chrome",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "firefox": "firefox",
    "brave": "brave",
    "notepad": "notepad",
    "calculator": "calc",
    "calc": "calc",
    "explorer": "explorer",
    "file explorer": "explorer",
    "files": "explorer",
    "vscode": "code",
    "vs code": "code",
    "visual studio code": "code",
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
    "control panel": "control",
    "cmd": "cmd",
    "command prompt": "cmd",
    "terminal": "wt" if IS_WINDOWS else "x-terminal-emulator",
    "powershell": "powershell",
    "task manager": "taskmgr",
    "taskmgr": "taskmgr",
    "paint": "mspaint",
    "word": "winword",
    "excel": "excel",
    "powerpoint": "powerpnt",
    "spotify": "spotify",
    "vlc": "vlc",
    "discord": "discord",
    "snipping tool": "snippingtool",
    "camera": "microsoft.windows.camera:",
    "store": "ms-windows-store:",
    "microsoft store": "ms-windows-store:",
}

WEB_APP_URLS: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "chatgpt": "https://chat.openai.com",
    "gemini": "https://gemini.google.com",
    "whatsapp web": "https://web.whatsapp.com",
    "google maps": "https://maps.google.com",
    "maps": "https://maps.google.com",
    "google drive": "https://drive.google.com",
    "drive": "https://drive.google.com",
    "netflix": "https://www.netflix.com",
    "instagram": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com",
    "reddit": "https://www.reddit.com",
}

KNOWLEDGE_PREFIXES = (
    "what is ",
    "what are ",
    "explain ",
    "define ",
    "tell me about ",
    "how does ",
    "how do ",
    "why is ",
    "why does ",
    "difference between ",
    "compare ",
)


def _ps_quote(value: str) -> str:
    return value.replace("'", "''")


def _run_ps(command: str, timeout: int = 12) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", command],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _find_chrome_exe() -> str | None:
    if IS_WINDOWS:
        candidates = [
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path.home() / "AppData" / "Local" / "Google" / "Chrome" / "Application" / "chrome.exe",
        ]
        for cand in candidates:
            if cand.is_file():
                return str(cand)
        return shutil.which("chrome")
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _open_url(url: str, *, prefer_chrome: bool = True) -> str:
    target = url.strip()
    if not target.startswith(("http://", "https://")):
        target = "https://" + target
    chrome = _find_chrome_exe() if prefer_chrome else None
    if chrome:
        subprocess.Popen([chrome, target])
        return f"Opened {target} in Google Chrome."
    if IS_WINDOWS:
        os.startfile(target)  # type: ignore[attr-defined]
        return f"Opened {target}."
    opener = shutil.which("xdg-open")
    if opener:
        subprocess.Popen([opener, target])
        return f"Opened {target}."
    return f"URL ready (no desktop browser available in this environment): {target}"


def _open_app(app: str) -> str:
    raw_name = app.strip()
    key = raw_name.lower()
    if not key:
        return "No application name provided."

    if key in WEB_APP_URLS:
        return _open_url(WEB_APP_URLS[key], prefer_chrome=True)

    # Handle minor typos like "open chromr" -> "chrome" or "open youtub" -> "youtube"
    if key not in APP_ALIASES:
        close_web = difflib.get_close_matches(key, WEB_APP_URLS.keys(), n=1, cutoff=0.82)
        if close_web:
            return _open_url(WEB_APP_URLS[close_web[0]], prefer_chrome=True)
        close_app = difflib.get_close_matches(key, APP_ALIASES.keys(), n=1, cutoff=0.82)
        if close_app:
            key = close_app[0]

    target = APP_ALIASES.get(key, raw_name)
    if key in ("chrome", "google chrome", "browser"):
        chrome = _find_chrome_exe()
        if chrome:
            subprocess.Popen([chrome])
            return "Opened Google Chrome."

    if IS_WINDOWS:
        if key == "spotify":
            spotify_exe = Path.home() / "AppData" / "Roaming" / "Spotify" / "Spotify.exe"
            if spotify_exe.is_file():
                subprocess.Popen([str(spotify_exe)])
                return "Opened Spotify."
        if target.endswith(":") or shutil.which(target):
            subprocess.Popen(f'start "" "{target}"', shell=True)
            return f"Opened {raw_name}."
        # Try Windows Start Menu / UWP Apps via Get-StartApps for any installed app
        safe_q = _ps_quote(raw_name)
        ps_cmd = (
            f"$app = Get-StartApps | Where-Object {{ $_.Name -like '*{safe_q}*' }} | "
            f"Select-Object -First 1; "
            f"if ($app) {{ Start-Process ('shell:AppsFolder\\' + $app.AppID); Write-Output $app.Name }}"
        )
        res = _run_ps(ps_cmd, timeout=8)
        found_name = (res.stdout or "").strip()
        if found_name:
            return f"Opened {found_name}."
        subprocess.Popen(f'start "" "{target}"', shell=True)
        return f"Attempted to launch {raw_name}."

    if shutil.which(target):
        subprocess.Popen([target])
        return f"Opened {raw_name}."
    return f"Application '{raw_name}' was not found on this platform."


def _web_search(query: str, *, open_browser: bool = True) -> str:
    clean_q = (query or "").strip()
    if not clean_q:
        return "No search query provided."
    encoded = urllib.parse.quote(clean_q)
    search_url = f"https://www.google.com/search?q={encoded}"
    browser_msg = _open_url(search_url, prefer_chrome=True) if open_browser else ""

    summary = ""
    try:
        api_url = f"https://api.duckduckgo.com/?q={encoded}&format=json&no_html=1&skip_disambig=1"
        req = urllib.request.Request(api_url, headers={"User-Agent": "PRANORA-VERONICA/1.0"})
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
            abstract = (data.get("AbstractText") or "").strip()
            if abstract:
                summary = abstract[:420]
            else:
                topics = data.get("RelatedTopics") or []
                for item in topics:
                    if isinstance(item, dict) and item.get("Text"):
                        summary = str(item["Text"])[:420]
                        break
    except Exception:
        pass

    if summary and browser_msg:
        return f"{browser_msg}\n\nSummary: {summary}"
    if summary:
        return summary
    return browser_msg or f"Search URL ready: {search_url}"


def _list_installed_apps(limit: int = 30) -> str:
    if not IS_WINDOWS:
        return "Installed Windows Start Apps listing is only available on Windows."
    res = _run_ps(
        f"(Get-StartApps | Sort-Object Name | Select-Object -First {int(limit)} -ExpandProperty Name) -join \"`n\"",
        timeout=10,
    )
    out = (res.stdout or "").strip()
    return out or "No installed apps found."


def _volume_control(action: str, level: int | None = None) -> str:
    if not IS_WINDOWS:
        return "Volume control requires a Windows desktop session."
    act = action.lower().strip()
    if level is not None:
        pct = max(0, min(100, int(level)))
        # Reset down then step up for predictable percentage via Windows key events
        steps = round(pct / 2)
        script = (
            "$w = New-Object -ComObject WScript.Shell; "
            "1..50 | ForEach-Object { $w.SendKeys([char]174) }; "
            f"1..{max(1, steps)} | ForEach-Object {{ $w.SendKeys([char]175) }}"
        )
        _run_ps(script)
        return f"Volume set to approximately {pct}%."
    if act in ("mute", "unmute"):
        _run_ps("$w = New-Object -ComObject WScript.Shell; $w.SendKeys([char]173)")
        return "Audio mute toggled."
    if act in ("increase", "up"):
        _run_ps(
            "$w = New-Object -ComObject WScript.Shell; "
            "1..5 | ForEach-Object { $w.SendKeys([char]175) }"
        )
        return "Volume increased."
    if act in ("decrease", "down"):
        _run_ps(
            "$w = New-Object -ComObject WScript.Shell; "
            "1..5 | ForEach-Object { $w.SendKeys([char]174) }"
        )
        return "Volume decreased."
    return f"Unknown volume action '{action}'."


def _media_control(action: str) -> str:
    if not IS_WINDOWS:
        return "Media control requires a Windows desktop session."
    codes = {"play_pause": 179, "pause": 179, "play": 179, "next": 176, "previous": 177, "stop": 178}
    code = codes.get(action.lower().strip())
    if not code:
        return f"Unknown media action '{action}'."
    _run_ps(f"$w = New-Object -ComObject WScript.Shell; $w.SendKeys([char]{code})")
    return f"Media {action} triggered."


def _set_brightness(level: int) -> str:
    lvl = max(0, min(100, int(level)))
    if not IS_WINDOWS:
        return "Screen brightness control requires Windows WMI."
    _run_ps(
        f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods)"
        f".WmiSetBrightness(1,{lvl})"
    )
    return f"Screen brightness set to {lvl}%."


def _control_window(action: str, title: str = "") -> str:
    try:
        import pygetwindow as gw  # type: ignore

        wins = gw.getWindowsWithTitle(title) if title else gw.getAllWindows()
        if not wins:
            return f"No window found matching '{title}'."
        win = wins[0]
        act = action.lower().strip()
        if act == "minimize":
            win.minimize()
        elif act == "maximize":
            win.maximize()
        elif act == "close":
            win.close()
        elif act == "focus":
            win.activate()
        elif act == "restore":
            win.restore()
        else:
            return f"Unsupported window action '{action}'."
        return f"Window '{win.title}' {act}d."
    except ImportError:
        if action.lower() == "minimize_all" and IS_WINDOWS:
            _run_ps("(New-Object -ComObject Shell.Application).MinimizeAll()")
            return "All windows minimized."
        return "pygetwindow is not installed."
    except Exception as exc:
        return f"Window control error: {exc}"


def _take_screenshot(path: str | None = None) -> str:
    target = Path(path) if path else (config.DATA_DIR / "screenshot.png")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        import pyautogui  # type: ignore

        img = pyautogui.screenshot()
        img.save(str(target))
        return f"Screenshot saved to {target}."
    except Exception as exc:
        return f"Screenshot failed: {exc}"


def _system_info() -> str:
    try:
        import psutil  # type: ignore

        cpu = psutil.cpu_percent(interval=0.2)
        ram = psutil.virtual_memory()
        disk = psutil.disk_usage(str(Path.home().anchor or "/"))
        battery = psutil.sensors_battery()
        bat_txt = (
            f" | Battery: {battery.percent:.0f}% ({'Charging' if battery.power_plugged else 'On battery'})"
            if battery
            else ""
        )
        return (
            f"CPU: {cpu:.1f}% | RAM: {ram.percent:.1f}% "
            f"({ram.used // (1024 ** 2)} MB / {ram.total // (1024 ** 2)} MB) | "
            f"Disk: {disk.percent:.1f}%{bat_txt}"
        )
    except Exception as exc:
        return f"System info unavailable: {exc}"


def _list_processes(limit: int = 12) -> str:
    try:
        import psutil  # type: ignore

        procs: list[tuple[float, str]] = []
        for proc in psutil.process_iter(["name", "pid", "cpu_percent", "memory_percent"]):
            try:
                cpu = float(proc.info.get("cpu_percent") or 0.0)
                mem = float(proc.info.get("memory_percent") or 0.0)
                procs.append((cpu + mem, f"{proc.info['name']} (PID {proc.info['pid']}, RAM {mem:.1f}%)"))
            except Exception:
                continue
        procs.sort(key=lambda item: item[0], reverse=True)
        return "\n".join(line for _, line in procs[:limit]) or "No active processes listed."
    except Exception as exc:
        return f"Process list error: {exc}"


def _run_shell(command: str) -> str:
    lowered = command.lower().strip()
    if any(bad in lowered for bad in BLOCKED_SHELL_PATTERNS):
        return "Blocked destructive shell command for safety."
    try:
        proc = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=15)
        out = (proc.stdout or proc.stderr or "").strip()
        return out[:1200] if out else f"Command completed (exit code {proc.returncode})."
    except Exception as exc:
        return f"Shell error: {exc}"


def list_pc_capabilities() -> list[dict[str, str]]:
    return [
        {"action": "open_app", "example": "open chrome / open notepad / open vscode / open whatsapp"},
        {"action": "list_installed_apps", "example": "list installed apps"},
        {"action": "open_url", "example": "open https://github.com"},
        {"action": "web_search", "example": "search the web for latest AI news / look up Python asyncio"},
        {"action": "google_search", "example": "search google for quantum computing"},
        {"action": "youtube_search", "example": "play lo-fi beats on youtube"},
        {"action": "volume_control", "example": "increase volume / mute volume / set volume to 60"},
        {"action": "media_control", "example": "pause music / next track / previous song"},
        {"action": "set_brightness", "example": "set brightness to 70"},
        {"action": "control_window", "example": "minimize chrome / close notepad / minimize all windows"},
        {"action": "type_text", "example": "type hello world"},
        {"action": "press_key", "example": "press ctrl+c / press enter"},
        {"action": "mouse_click", "example": "click 500 300"},
        {"action": "scroll", "example": "scroll down / scroll up"},
        {"action": "take_screenshot", "example": "take a screenshot"},
        {"action": "lock_screen", "example": "lock my pc"},
        {"action": "sleep_pc", "example": "put pc to sleep"},
        {"action": "shutdown_pc", "example": "shutdown pc / cancel shutdown"},
        {"action": "restart_pc", "example": "restart pc"},
        {"action": "wifi_control", "example": "turn off wifi / turn on wifi"},
        {"action": "system_info", "example": "system status / battery status"},
        {"action": "list_processes", "example": "list running processes"},
        {"action": "kill_process", "example": "close process notepad.exe"},
        {"action": "search_files", "example": "find file resume"},
        {"action": "switch_voice_profile", "example": "switch to ultron voice / use veronica voice"},
        {"action": "run_shell", "example": "run command ipconfig"},
    ]


def detect_pc_command(text: str) -> tuple[str | None, dict[str, Any]]:
    """Map natural-language user instructions to an actionable PC control tool."""
    raw = (text or "").strip()
    if not raw:
        return None, {}
    lower = raw.lower().strip()

    # Do not hijack informational / conceptual questions
    if any(lower.startswith(prefix) for prefix in KNOWLEDGE_PREFIXES):
        return None, {}

    # Voice & Persona hot-switching by voice or text
    if any(k in lower for k in (
        "ultron voice", "switch to ultron", "activate ultron", "use ultron",
        "behave like ultron", "act like ultron", "full ultron", "be ultron", "ultron mode",
    )):
        return "switch_voice_profile", {"profile": "ULTRON"}
    if any(k in lower for k in (
        "veronica voice", "switch to veronica", "activate veronica", "use veronica",
        "behave like veronica", "act like veronica", "veronica mode",
    )):
        return "switch_voice_profile", {"profile": "VERONICA"}
    if any(k in lower for k in ("natural voice", "switch to natural")):
        return "switch_voice_profile", {"profile": "NATURAL"}

    # Google Meet & Zoom meeting control (checked before generic open_url)
    if any(k in lower for k in (
        "leave meeting", "leave the meeting", "end meeting", "end the meeting",
        "stop meeting", "stop the meeting", "stop attending",
    )):
        return "leave_meeting", {}
    if any(k in lower for k in (
        "summarize meeting", "summarize the meeting", "meeting summary",
        "summary of meeting", "summary of the meeting", "summarize my meeting",
    )):
        return "summarize_meeting", {}
    if (
        "meet.google.com" in lower
        or "zoom.us" in lower
        or "zoommtg://" in lower
        or (
            any(w in lower for w in ("attend", "join"))
            and any(p in lower for p in ("meeting", "meet", "zoom"))
        )
    ):
        from .meeting import parse_meeting_target
        parsed = parse_meeting_target(raw)
        if parsed:
            return "attend_meeting", {"url": parsed[1], "platform": parsed[0], "title": parsed[2]}

    # Explicit URL
    url_match = re.search(r"https?://\S+", raw)
    if url_match and any(w in lower for w in ("open", "go to", "browse", "launch", "visit")):
        return "open_url", {"url": url_match.group(0)}

    # Chrome + search combo ("open chrome and search ...")
    chrome_search = re.match(
        r"^(?:open|launch)\s+(?:google\s+)?chrome\s+(?:and\s+)?(?:search(?:\s+for)?|google|look\s+up)\s+(.+)$",
        lower,
    )
    if chrome_search:
        return "web_search", {"query": chrome_search.group(1).strip()}

    # Chrome + URL/site ("open youtube in chrome", "open github.com in chrome")
    chrome_site = re.match(r"^(?:open|launch|go to)\s+(.+?)\s+in\s+(?:google\s+)?chrome$", lower)
    if chrome_site:
        site = chrome_site.group(1).strip()
        return "open_url", {"url": WEB_APP_URLS.get(site, site)}

    # YouTube & Web/Google search
    yt_match = re.search(r"(?:search youtube for|play|youtube)\s+(.+?)(?:\s+on youtube)?$", lower)
    if "youtube" in lower and yt_match and not lower.startswith("open youtube"):
        q = re.sub(r"\b(on youtube|youtube|search|play)\b", "", yt_match.group(1)).strip(" .,")
        return "youtube_search", {"query": q or "music"}

    g_match = re.match(
        r"^(?:search\s+(?:the\s+)?(?:web|internet|google)\s+(?:for\s+)?|google\s+search\s+(?:for\s+)?|google\s+|web\s+search\s+(?:for\s+)?|look\s+up\s+)(.+)$",
        lower,
    )
    if g_match:
        return "web_search", {"query": g_match.group(1).strip()}

    # Generic "search for <topic>" or "search <topic>" (unless file search)
    gen_search = re.match(r"^search\s+(?:for\s+)?(.+)$", lower)
    if gen_search and not re.match(r"^files?\b", gen_search.group(1).strip()):
        return "web_search", {"query": gen_search.group(1).strip()}

    if any(k in lower for k in ("list installed apps", "installed apps", "list apps", "what apps are installed")):
        return "list_installed_apps", {}

    # Power & Lock controls
    if any(k in lower for k in ("cancel shutdown", "abort shutdown", "stop shutdown")):
        return "cancel_shutdown", {}
    if any(k in lower for k in ("lock pc", "lock my pc", "lock screen", "lock the screen", "lock computer")):
        return "lock_screen", {}
    if any(k in lower for k in ("shutdown pc", "shut down pc", "shutdown computer", "turn off pc")):
        return "shutdown_pc", {"delay": 15}
    if any(k in lower for k in ("restart pc", "reboot pc", "restart computer", "reboot computer")):
        return "restart_pc", {"delay": 15}
    if any(k in lower for k in ("sleep pc", "put pc to sleep", "sleep computer")):
        return "sleep_pc", {}

    # Volume & Media
    if "volume" in lower:
        m = re.search(r"(\d{1,3})", lower)
        if m and any(w in lower for w in ("set", "to")):
            return "volume_control", {"action": "set", "level": int(m.group(1))}
        if any(w in lower for w in ("mute", "silence")):
            return "volume_control", {"action": "mute"}
        if "unmute" in lower:
            return "volume_control", {"action": "unmute"}
        if any(w in lower for w in ("up", "increase", "raise", "louder", "high")):
            return "volume_control", {"action": "increase"}
        if any(w in lower for w in ("down", "decrease", "lower", "quieter")):
            return "volume_control", {"action": "decrease"}

    if any(k in lower for k in ("pause music", "play music", "pause media", "play pause", "resume music")):
        return "media_control", {"action": "play_pause"}
    if any(k in lower for k in ("next track", "next song", "skip song")):
        return "media_control", {"action": "next"}
    if any(k in lower for k in ("previous track", "previous song", "prev song")):
        return "media_control", {"action": "previous"}

    # Brightness
    if "brightness" in lower:
        m = re.search(r"(\d{1,3})", lower)
        if m:
            return "set_brightness", {"level": int(m.group(1))}

    # WiFi
    if any(k in lower for k in ("turn off wifi", "disable wifi", "wifi off")):
        return "wifi_control", {"action": "disable"}
    if any(k in lower for k in ("turn on wifi", "enable wifi", "wifi on")):
        return "wifi_control", {"action": "enable"}

    # Screenshot
    if any(k in lower for k in ("take a screenshot", "take screenshot", "capture screen")):
        return "take_screenshot", {}

    # Window controls
    if any(k in lower for k in ("minimize all", "show desktop", "hide all windows")):
        return "minimize_all", {}
    win_match = re.match(r"^(minimize|maximize|close|focus|restore)\s+(?:window\s+)?(.+)$", lower)
    if win_match and win_match.group(1) != "close":
        return "control_window", {"action": win_match.group(1), "title": win_match.group(2).strip()}
    if win_match and win_match.group(1) == "close":
        target = win_match.group(2).strip()
        if target.endswith(".exe"):
            return "kill_process", {"name": target}
        return "control_window", {"action": "close", "title": target}

    # Open app / URL
    open_match = re.match(r"^(?:open|launch|start)\s+(.+)$", lower)
    if open_match:
        target = open_match.group(1).strip().rstrip(".")
        if "." in target and " " not in target and not target.endswith(".exe"):
            return "open_url", {"url": target}
        return "open_app", {"app": target}

    # Input control (type / press / scroll / click)
    type_match = re.match(r"^type\s+(.+)$", raw, re.IGNORECASE)
    if type_match:
        return "type_text", {"text": type_match.group(1)}

    press_match = re.match(r"^press\s+(?:key\s+)?([a-zA-Z0-9+_ -]+)$", lower)
    if press_match:
        return "press_key", {"key": press_match.group(1).strip().replace(" ", "+")}

    if lower in ("scroll down", "scroll up"):
        return "scroll", {"direction": "down" if "down" in lower else "up", "amount": 5}

    click_match = re.match(r"^click\s+(\d+)\s+(\d+)$", lower)
    if click_match:
        return "mouse_click", {"x": int(click_match.group(1)), "y": int(click_match.group(2))}

    # Processes & System stats
    if any(k in lower for k in ("list processes", "running processes", "what apps are running")):
        return "list_processes", {}
    kill_match = re.match(r"^(?:kill|terminate)\s+(?:process\s+)?(\S+)$", lower)
    if kill_match:
        name = kill_match.group(1)
        if IS_WINDOWS and not name.endswith(".exe"):
            name += ".exe"
        return "kill_process", {"name": name}

    if any(k in lower for k in ("system stats", "system status", "cpu usage", "ram usage", "battery status")):
        return "system_info", {}

    # File search
    find_match = re.match(r"^(?:find|search)\s+files?\s+(?:named\s+)?(.+)$", lower)
    if find_match:
        return "search_files", {"query": find_match.group(1).strip()}

    # Explicit shell command
    shell_match = re.match(r"^(?:run command|execute command|shell)\s+(.+)$", raw, re.IGNORECASE)
    if shell_match:
        return "run_shell", {"command": shell_match.group(1).strip()}

    return None, {}


def execute_pc_command(action: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute a PC control action and return a structured result."""
    res = _execute_pc_command_raw(action, args)
    try:
        from . import persona

        if isinstance(res, dict) and "result" in res:
            res["result"] = persona.format_pc_reply(action, str(res["result"]))
    except Exception:
        pass
    return res


def _execute_pc_command_raw(action: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    params = dict(args or {})
    try:
        if action == "switch_voice_profile":
            from . import db
            from .voice import get_voice_manager

            profile = str(params.get("profile") or "ULTRON").upper()
            updated = get_voice_manager().set_profile(profile)
            if profile in ("ULTRON", "VERONICA"):
                try:
                    db.set_setting("assistant_persona", profile)
                except Exception:
                    pass
            msg = f"Voice profile switched to {updated['active_profile']}."
            return {"ok": True, "action": action, "result": msg, "profile": updated["active_profile"]}

        if action == "open_app":
            return {"ok": True, "action": action, "result": _open_app(str(params.get("app") or ""))}

        if action == "list_installed_apps":
            return {"ok": True, "action": action, "result": _list_installed_apps()}

        if action == "open_url":
            return {"ok": True, "action": action, "result": _open_url(str(params.get("url") or ""))}

        if action in ("google_search", "web_search"):
            return {
                "ok": True,
                "action": action,
                "result": _web_search(str(params.get("query") or "")),
            }

        if action == "youtube_search":
            q = urllib.parse.quote(str(params.get("query") or ""))
            return {"ok": True, "action": action, "result": _open_url(f"https://www.youtube.com/results?search_query={q}")}

        if action == "volume_control":
            return {
                "ok": True,
                "action": action,
                "result": _volume_control(str(params.get("action") or "increase"), params.get("level")),
            }

        if action == "media_control":
            return {"ok": True, "action": action, "result": _media_control(str(params.get("action") or "play_pause"))}

        if action == "set_brightness":
            return {"ok": True, "action": action, "result": _set_brightness(int(params.get("level") or 75))}

        if action == "control_window":
            return {
                "ok": True,
                "action": action,
                "result": _control_window(str(params.get("action") or "focus"), str(params.get("title") or "")),
            }

        if action == "minimize_all":
            return {"ok": True, "action": action, "result": _control_window("minimize_all")}

        if action == "take_screenshot":
            return {"ok": True, "action": action, "result": _take_screenshot(params.get("path"))}

        if action == "lock_screen":
            if not IS_WINDOWS:
                return {"ok": False, "action": action, "result": "Lock screen requires Windows."}
            subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"])
            return {"ok": True, "action": action, "result": "PC screen locked."}

        if action == "sleep_pc":
            if not IS_WINDOWS:
                return {"ok": False, "action": action, "result": "Sleep PC requires Windows."}
            subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
            return {"ok": True, "action": action, "result": "Putting PC to sleep."}

        if action == "shutdown_pc":
            delay = max(5, int(params.get("delay") or 15))
            if not IS_WINDOWS:
                return {"ok": False, "action": action, "result": "Shutdown command requires Windows."}
            subprocess.run(["shutdown", "/s", "/t", str(delay)], check=False)
            return {"ok": True, "action": action, "result": f"PC will shut down in {delay} seconds."}

        if action == "restart_pc":
            delay = max(5, int(params.get("delay") or 15))
            if not IS_WINDOWS:
                return {"ok": False, "action": action, "result": "Restart command requires Windows."}
            subprocess.run(["shutdown", "/r", "/t", str(delay)], check=False)
            return {"ok": True, "action": action, "result": f"PC will restart in {delay} seconds."}

        if action == "cancel_shutdown":
            if not IS_WINDOWS:
                return {"ok": False, "action": action, "result": "Cancel shutdown requires Windows."}
            subprocess.run(["shutdown", "/a"], check=False)
            return {"ok": True, "action": action, "result": "Scheduled shutdown cancelled."}

        if action == "wifi_control":
            act = str(params.get("action") or "status").lower()
            if not IS_WINDOWS:
                return {"ok": False, "action": action, "result": "WiFi control requires Windows netsh."}
            if act in ("enable", "disable"):
                subprocess.run(["netsh", "interface", "set", "interface", "Wi-Fi", act], capture_output=True)
                return {"ok": True, "action": action, "result": f"WiFi {act}d."}
            r = subprocess.run(["netsh", "interface", "show", "interface", "Wi-Fi"], capture_output=True, text=True)
            return {"ok": True, "action": action, "result": (r.stdout or "WiFi status checked.")[:300]}

        if action == "type_text":
            import pyautogui  # type: ignore

            text = str(params.get("text") or "")
            pyautogui.write(text, interval=0.03)
            return {"ok": True, "action": action, "result": f"Typed: {text[:60]}"}

        if action == "press_key":
            import pyautogui  # type: ignore

            key = str(params.get("key") or "enter").lower()
            if "+" in key:
                pyautogui.hotkey(*[k.strip() for k in key.split("+") if k.strip()])
            else:
                pyautogui.press(key)
            return {"ok": True, "action": action, "result": f"Pressed {key}."}

        if action == "mouse_click":
            import pyautogui  # type: ignore

            x, y = int(params.get("x") or 0), int(params.get("y") or 0)
            pyautogui.click(x, y)
            return {"ok": True, "action": action, "result": f"Clicked ({x}, {y})."}

        if action == "scroll":
            import pyautogui  # type: ignore

            direction = str(params.get("direction") or "down")
            amount = int(params.get("amount") or 5)
            pyautogui.scroll(amount if direction == "up" else -amount)
            return {"ok": True, "action": action, "result": f"Scrolled {direction}."}

        if action == "system_info":
            return {"ok": True, "action": action, "result": _system_info()}

        if action == "list_processes":
            return {"ok": True, "action": action, "result": _list_processes()}

        if action == "kill_process":
            name = str(params.get("name") or "")
            if not IS_WINDOWS:
                return {"ok": False, "action": action, "result": "Process kill requires Windows taskkill."}
            res = subprocess.run(["taskkill", "/f", "/im", name], capture_output=True, text=True)
            ok = "SUCCESS" in (res.stdout or "")
            return {
                "ok": ok,
                "action": action,
                "result": f"Terminated {name}." if ok else (res.stderr or res.stdout or "Failed")[:200],
            }

        if action == "search_files":
            query = str(params.get("query") or "").lower().strip()
            root = Path(str(params.get("path") or Path.home()))
            hits: list[str] = []
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in ("AppData", "node_modules")]
                for fname in filenames:
                    if query in fname.lower():
                        hits.append(os.path.join(dirpath, fname))
                        if len(hits) >= 10:
                            break
                if len(hits) >= 10:
                    break
            return {
                "ok": True,
                "action": action,
                "result": "\n".join(hits) if hits else f"No files found matching '{query}'.",
            }

        if action == "create_folder":
            folder = Path(str(params.get("path") or ""))
            folder.mkdir(parents=True, exist_ok=True)
            return {"ok": True, "action": action, "result": f"Created folder: {folder}"}

        if action == "run_shell":
            return {"ok": True, "action": action, "result": _run_shell(str(params.get("command") or ""))}

        if action == "attend_meeting":
            import asyncio
            from . import meeting as _meeting
            url = str(params.get("url") or "")
            title = params.get("title")
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
            if loop and loop.is_running():
                msg = _open_url(url, prefer_chrome=True)
                return {
                    "ok": bool(msg),
                    "action": action,
                    "result": f"Joined meeting in Real Chrome: {url}. Open the Meetings tab for live capture & summary.",
                }
            st = asyncio.run(_meeting.get_manager().start_meeting(url, title=title))
            m = st.get("meeting") or {}
            return {
                "ok": True,
                "action": action,
                "result": f"Attending {m.get('title') or url} (capture: {st.get('audio_source') or 'browser'}).",
            }

        if action == "leave_meeting":
            import asyncio
            from . import meeting as _meeting
            ended = asyncio.run(_meeting.get_manager().stop_active_meeting(mark_completed=True))
            if not ended:
                return {"ok": True, "action": action, "result": "No active meeting to leave."}
            return {"ok": True, "action": action, "result": f"Left meeting '{ended['title']}'."}

        if action == "summarize_meeting":
            import asyncio
            from . import meeting as _meeting
            summary_row = asyncio.run(_meeting.get_manager().summarize_meeting())
            return {
                "ok": True,
                "action": action,
                "result": str(summary_row.get("summary") or "Summary completed."),
            }

        return {"ok": False, "action": action, "result": f"Unknown PC control action '{action}'."}
    except Exception as exc:
        return {"ok": False, "action": action, "result": f"PC control error ({action}): {exc}"}
