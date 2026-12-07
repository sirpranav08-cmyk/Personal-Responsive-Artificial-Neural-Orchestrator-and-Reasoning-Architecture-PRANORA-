"""Live system metrics sampled from psutil (no fabricated numbers)."""
from __future__ import annotations

import asyncio
import os
import time
from collections import deque
from datetime import datetime

try:
    import psutil
except ImportError:  # pragma: no cover - psutil is a declared dependency
    psutil = None  # type: ignore

SAMPLE_SECONDS = 3.0
HISTORY = 120

_started = time.time()
_process = psutil.Process(os.getpid()) if psutil else None
_history: deque[dict] = deque(maxlen=HISTORY)
_task: asyncio.Task | None = None
_last_error: str | None = None


def _sample() -> dict:
    if psutil is None:
        return {"available": False, "error": "psutil is not installed"}
    memory = psutil.virtual_memory()
    try:
        disk = psutil.disk_usage(os.path.abspath(os.sep))
        disk_percent = disk.percent
        disk_total = disk.total
        disk_free = disk.free
    except Exception:
        disk_percent = disk_total = disk_free = None
    cpu_times = psutil.cpu_times_percent(interval=None)
    sample = {
        "available": True,
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "cpu_percent": psutil.cpu_percent(interval=None),
        "cpu_user": cpu_times.user,
        "cpu_system": cpu_times.system,
        "cpu_count": psutil.cpu_count(logical=True),
        "ram_percent": memory.percent,
        "ram_used_bytes": memory.used,
        "ram_total_bytes": memory.total,
        "disk_percent": disk_percent,
        "disk_total_bytes": disk_total,
        "disk_free_bytes": disk_free,
    }
    battery = None
    try:
        info = psutil.sensors_battery()
        if info is not None:
            battery = {"percent": round(info.percent), "plugged": info.power_plugged}
    except Exception:
        battery = None
    sample["battery"] = battery
    if _process is not None:
        try:
            with _process.oneshot():
                sample["process_rss_bytes"] = _process.memory_info().rss
                sample["process_cpu_percent"] = _process.cpu_percent(interval=None)
                sample["process_threads"] = _process.num_threads()
                sample["process_uptime_seconds"] = round(time.time() - _process.create_time())
        except Exception:
            pass
    sample["app_uptime_seconds"] = round(time.time() - _started)
    return sample


async def _loop() -> None:
    global _last_error
    while True:
        try:
            sample = await asyncio.to_thread(_sample)
            _history.append(sample)
            _last_error = None
        except Exception as exc:
            _last_error = f"{type(exc).__name__}: {exc}"
        await asyncio.sleep(SAMPLE_SECONDS)


def start() -> None:
    global _task
    if _task and not _task.done():
        return
    _task = asyncio.create_task(_loop())


async def stop() -> None:
    global _task
    if _task:
        _task.cancel()
        try:
            await _task
        except (asyncio.CancelledError, Exception):
            pass
        _task = None


def latest() -> dict:
    if not _history:
        sample = _sample()
        _history.append(sample)
        return sample
    return _history[-1]


def history() -> list[dict]:
    return list(_history)


def uptime_seconds() -> int:
    return round(time.time() - _started)


def status() -> dict:
    return {
        "available": psutil is not None,
        "sampler_running": _task is not None and not _task.done(),
        "sample_seconds": SAMPLE_SECONDS,
        "samples": len(_history),
        "last_error": _last_error,
        "uptime_seconds": uptime_seconds(),
    }
