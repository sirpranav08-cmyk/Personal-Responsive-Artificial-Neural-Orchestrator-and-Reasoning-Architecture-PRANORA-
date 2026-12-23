"""Scheduled automation with real execution and honest run logs."""
from __future__ import annotations

import asyncio
import subprocess
import sys
from datetime import datetime, timedelta

from . import config, db, pc_control, persona, providers

TICK_SECONDS = 10

_state = {
    "running": False,
    "started_at": None,
    "last_tick": None,
    "ticks": 0,
    "last_error": None,
    "executed": 0,
    "failed": 0,
}
_task: asyncio.Task | None = None


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip().replace("Z", "")
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def compute_next_run(schedule: dict, after: datetime | None = None) -> datetime | None:
    now = (after or datetime.now()).replace(microsecond=0)
    kind = (schedule or {}).get("type")

    if kind == "once":
        return parse_iso(schedule.get("at"))

    if kind == "daily":
        raw = str(schedule.get("time") or "09:00")
        try:
            hour, minute = [int(part) for part in raw.split(":")[:2]]
        except (ValueError, IndexError):
            hour, minute = 9, 0
        candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= now:
            candidate += timedelta(days=1)
        return candidate

    if kind == "interval":
        try:
            minutes = max(1, int(schedule.get("minutes") or 30))
        except (TypeError, ValueError):
            minutes = 30
        return now + timedelta(minutes=minutes)

    return None


def validate_schedule(schedule: dict) -> datetime | None:
    kind = (schedule or {}).get("type")
    if kind not in ("once", "daily", "interval"):
        raise ValueError("Schedule type must be 'once', 'daily' or 'interval'.")
    if kind == "once" and not parse_iso(schedule.get("at")):
        raise ValueError("A one-off schedule needs a valid date and time (YYYY-MM-DDTHH:MM).")
    if kind == "daily":
        raw = str(schedule.get("time") or "")
        if ":" not in raw:
            raise ValueError("A daily schedule needs a time in HH:MM format.")
    if kind == "interval":
        try:
            if int(schedule.get("minutes") or 0) < 1:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("An interval schedule needs at least 1 minute.") from None
    return compute_next_run(schedule)


def _notify(title: str, message: str) -> tuple[bool, str]:
    """Deliver a desktop notification. Returns (delivered, detail)."""
    if sys.platform == "win32":
        try:
            base = str(config.BASE_DIR)
            if base not in sys.path:
                sys.path.insert(0, base)
            import win_notify  # type: ignore

            win_notify.notify(title, message)
            return True, "Desktop notification sent."
        except Exception as exc:
            return False, f"Notification could not be delivered: {exc}"
    return False, f"Desktop notifications are not implemented for platform '{sys.platform}'."


async def execute_automation(automation: dict, trigger: str = "schedule") -> dict:
    action = automation.get("action") or {}
    started_at = datetime.now().isoformat(timespec="seconds")
    output, error, status = None, None, "success"

    try:
        kind = action.get("type")
        if kind == "notify":
            title = action.get("title") or automation.get("title") or "VERONICA"
            message = action.get("message") or automation.get("title") or ""
            delivered, detail = await asyncio.to_thread(_notify, title, message)
            output = detail
            if not delivered:
                status = "failed"
                error = detail
        elif kind == "prompt":
            prompt = (action.get("prompt") or "").strip()
            if not prompt:
                raise ValueError("The prompt action has no prompt text.")
            settings = db.get_settings()
            if settings.get("pc_control_enabled", True):
                pc_action, pc_args = pc_control.detect_pc_command(prompt)
                if pc_action:
                    pc_res = await asyncio.to_thread(pc_control.execute_pc_command, pc_action, pc_args)
                    output = str(pc_res.get("result") or "Done.")
            if not output:
                result = await providers.complete(
                    settings.get("active_provider", "ollama"),
                    settings.get("active_model", config.DEFAULT_MODEL),
                    [
                        {"role": "system", "content": persona.system_prompt()},
                        {"role": "user", "content": prompt},
                    ],
                    float(settings.get("temperature", 0.7)),
                )
                output = result["text"]
            if not output:
                raise ValueError("The model returned an empty response.")
            if action.get("save_to_memory"):
                db.add_memory(
                    f"{prompt}\n\n\u2192 {output[:400]}",
                    kind="note",
                    source=f"automation:{automation['id']}",
                )
        else:
            raise ValueError(f"Unknown action type '{kind}'.")
    except Exception as exc:
        status, error = "failed", f"{type(exc).__name__}: {exc}"

    db.add_run(automation["id"], status, output=output, error=error, started_at=started_at)
    now = datetime.now()
    schedule = automation.get("schedule") or {}
    if schedule.get("type") == "once":
        db.update_automation(
            automation["id"], enabled=False, last_run=now.isoformat(timespec="seconds"),
            last_status=status, next_run=None,
        )
    else:
        next_run = compute_next_run(schedule, now)
        db.update_automation(
            automation["id"], last_run=now.isoformat(timespec="seconds"),
            last_status=status,
            next_run=next_run.isoformat(timespec="seconds") if next_run else None,
        )

    if status == "success":
        _state["executed"] += 1
    else:
        _state["failed"] += 1

    return {
        "automation_id": automation["id"],
        "title": automation.get("title"),
        "status": status,
        "output": output,
        "error": error,
        "trigger": trigger,
    }


async def tick() -> list[dict]:
    now = datetime.now()
    _state["last_tick"] = now.isoformat(timespec="seconds")
    _state["ticks"] += 1
    results = []
    try:
        due = db.due_automations(now.isoformat(timespec="seconds"))
        for automation in due:
            results.append(await execute_automation(automation))
        _state["last_error"] = None
    except Exception as exc:
        _state["last_error"] = f"{type(exc).__name__}: {exc}"
    return results


async def _loop() -> None:
    _state["running"] = True
    while True:
        await tick()
        await asyncio.sleep(TICK_SECONDS)


def start() -> None:
    global _task
    if _task and not _task.done():
        return
    _state["started_at"] = datetime.now().isoformat(timespec="seconds")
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
    _state["running"] = False


def status() -> dict:
    stats = db.automation_stats()
    return {
        "running": _state["running"] and _task is not None and not _task.done(),
        "started_at": _state["started_at"],
        "last_tick": _state["last_tick"],
        "ticks": _state["ticks"],
        "last_error": _state["last_error"],
        "tick_seconds": TICK_SECONDS,
        "executed_this_session": _state["executed"],
        "failed_this_session": _state["failed"],
        "total": stats["total"],
        "enabled": stats["enabled"],
        "runs": stats["runs"],
        "failed_runs": stats["failed"],
        "notifications_supported": sys.platform == "win32",
    }
