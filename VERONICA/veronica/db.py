"""SQLite persistence for the unified VERONICA application.

Uses the standard library only. A connection per operation keeps this safe
across FastAPI's worker threads without sharing cursors.
"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'auto',
    model TEXT,
    provider TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    model TEXT,
    provider TEXT,
    latency_ms INTEGER,
    tokens INTEGER,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, id);

CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'fact',
    key TEXT,
    value TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    pinned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS automations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    action TEXT NOT NULL,
    schedule TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    next_run TEXT,
    last_run TEXT,
    last_status TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS automation_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    automation_id TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    output TEXT,
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_auto ON automation_runs(automation_id, id);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    extension TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    char_count INTEGER,
    status TEXT NOT NULL DEFAULT 'stored',
    error TEXT,
    text TEXT,
    summary TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meetings (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT 'google_meet',
    url TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    capture_mode TEXT NOT NULL DEFAULT 'auto',
    transcript TEXT NOT NULL DEFAULT '',
    summary TEXT,
    error TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

_now = lambda: datetime.now().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    config.ensure_directories()
    conn = sqlite3.connect(str(config.DB_PATH), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def execute(sql: str, params: Iterable[Any] = ()) -> int:
    with connect() as conn:
        cur = conn.execute(sql, tuple(params))
        conn.commit()
        return cur.rowcount


def query(sql: str, params: Iterable[Any] = ()) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]


def query_one(sql: str, params: Iterable[Any] = ()) -> dict | None:
    rows = query(sql, params)
    return rows[0] if rows else None


def init_db() -> None:
    config.ensure_directories()
    with connect() as conn:
        conn.executescript(SCHEMA)
        conn.commit()


# ── settings ────────────────────────────────────────────────────────────────

DEFAULT_SETTINGS: dict[str, Any] = {
    "active_provider": config.DEFAULT_PROVIDER,
    "active_model": config.DEFAULT_MODEL,
    "temperature": 0.7,
    "context_messages": config.CONTEXT_MESSAGES,
    "chat_language": "auto",
    "tts_voice": "",
    "tts_rate": config.TTS_RATE,
    "tts_auto_speak": False,
    "assistant_persona": "ULTRON",
    "voice_profile": "ULTRON",
    "tts_mode": "hybrid",
    "tts_preferred_provider": "offline",
    "wake_word_enabled": True,
    "wake_words": ["veronica", "hey veronica", "ultron", "hey ultron", "pranora"],
    "wake_open_ui": True,
    "pc_control_enabled": True,
    "stt_model": config.WHISPER_MODEL,
    "memory_autosave": True,
    "show_illustrative_telemetry": True,
}


def get_setting(key: str, default: Any = None) -> Any:
    row = query_one("SELECT value FROM settings WHERE key = ?", (key,))
    if not row:
        return DEFAULT_SETTINGS.get(key, default)
    try:
        return json.loads(row["value"])
    except (ValueError, TypeError):
        return row["value"]


def get_settings() -> dict[str, Any]:
    merged = dict(DEFAULT_SETTINGS)
    for row in query("SELECT key, value FROM settings"):
        try:
            merged[row["key"]] = json.loads(row["value"])
        except (ValueError, TypeError):
            merged[row["key"]] = row["value"]
    return merged


def set_setting(key: str, value: Any) -> None:
    execute(
        "INSERT INTO settings(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value, ensure_ascii=False)),
    )


# ── conversations ───────────────────────────────────────────────────────────

def new_id() -> str:
    return uuid.uuid4().hex[:16]


def create_conversation(title: str = "New conversation", language: str = "auto") -> dict:
    cid = new_id()
    now = _now()
    execute(
        "INSERT INTO conversations(id, title, language, created_at, updated_at) "
        "VALUES(?,?,?,?,?)",
        (cid, title or "New conversation", language, now, now),
    )
    return get_conversation(cid)  # type: ignore[return-value]


def get_conversation(cid: str) -> dict | None:
    return query_one("SELECT * FROM conversations WHERE id = ?", (cid,))


def list_conversations(limit: int = 100) -> list[dict]:
    rows = query(
        "SELECT c.*, "
        "(SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count, "
        "(SELECT content FROM messages m WHERE m.conversation_id = c.id "
        " ORDER BY m.id DESC LIMIT 1) AS last_message "
        "FROM conversations c ORDER BY c.updated_at DESC LIMIT ?",
        (limit,),
    )
    return rows


def rename_conversation(cid: str, title: str) -> None:
    execute(
        "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
        (title[:120], _now(), cid),
    )


def delete_conversation(cid: str) -> None:
    execute("DELETE FROM messages WHERE conversation_id = ?", (cid,))
    execute("DELETE FROM conversations WHERE id = ?", (cid,))


def touch_conversation(cid: str) -> None:
    execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (_now(), cid))


def add_message(
    conversation_id: str,
    role: str,
    content: str,
    *,
    model: str | None = None,
    provider: str | None = None,
    latency_ms: int | None = None,
    tokens: int | None = None,
) -> dict:
    now = _now()
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO messages(conversation_id, role, content, model, provider, "
            "latency_ms, tokens, created_at) VALUES(?,?,?,?,?,?,?,?)",
            (conversation_id, role, content, model, provider, latency_ms, tokens, now),
        )
        conn.execute(
            "UPDATE conversations SET updated_at = ?, model = COALESCE(?, model), "
            "provider = COALESCE(?, provider) WHERE id = ?",
            (now, model, provider, conversation_id),
        )
        conn.commit()
        mid = cur.lastrowid
    return query_one("SELECT * FROM messages WHERE id = ?", (mid,))  # type: ignore[return-value]


def list_messages(conversation_id: str) -> list[dict]:
    return query(
        "SELECT * FROM messages WHERE conversation_id = ? ORDER BY id ASC",
        (conversation_id,),
    )


def delete_message(mid: int) -> None:
    execute("DELETE FROM messages WHERE id = ?", (mid,))


def delete_trailing_assistant_messages(conversation_id: str) -> int:
    removed = 0
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, role FROM messages WHERE conversation_id = ? ORDER BY id DESC",
            (conversation_id,),
        ).fetchall()
        ids_to_delete = []
        for row in rows:
            if row["role"] == "assistant":
                ids_to_delete.append(row["id"])
            else:
                break
        if ids_to_delete:
            placeholders = ",".join("?" for _ in ids_to_delete)
            cur = conn.execute(
                f"DELETE FROM messages WHERE id IN ({placeholders})",
                tuple(ids_to_delete),
            )
            conn.commit()
            removed = cur.rowcount
    return removed


def conversation_stats() -> dict:
    row = query_one(
        "SELECT (SELECT COUNT(*) FROM conversations) AS conversations, "
        "(SELECT COUNT(*) FROM messages) AS messages"
    ) or {}
    latency = query_one(
        "SELECT COUNT(latency_ms) AS samples, AVG(latency_ms) AS avg_ms "
        "FROM messages WHERE role = 'assistant' AND latency_ms IS NOT NULL"
    ) or {}
    tokens = query_one(
        "SELECT SUM(tokens) AS total FROM messages WHERE tokens IS NOT NULL"
    ) or {}
    today = query_one(
        "SELECT COUNT(*) AS c FROM messages WHERE created_at >= ?",
        (datetime.now().strftime("%Y-%m-%d"),),
    ) or {}
    return {
        "conversations": row.get("conversations", 0),
        "messages": row.get("messages", 0),
        "messages_today": today.get("c", 0),
        "latency_samples": latency.get("samples", 0) or 0,
        "avg_latency_ms": round(latency["avg_ms"], 1) if latency.get("avg_ms") else None,
        "total_tokens": tokens.get("total"),
    }


def latency_percentiles() -> dict:
    rows = query(
        "SELECT latency_ms FROM messages WHERE role = 'assistant' "
        "AND latency_ms IS NOT NULL ORDER BY latency_ms ASC"
    )
    values = [r["latency_ms"] for r in rows]
    if not values:
        return {"count": 0, "p50": None, "p95": None, "min": None, "max": None}

    def pct(p: float) -> int:
        idx = min(len(values) - 1, max(0, int(round((p / 100) * (len(values) - 1)))))
        return int(values[idx])

    return {
        "count": len(values),
        "p50": pct(50),
        "p95": pct(95),
        "min": int(values[0]),
        "max": int(values[-1]),
    }


# ── memories ────────────────────────────────────────────────────────────────

def add_memory(value: str, kind: str = "fact", key: str | None = None,
               source: str = "manual", pinned: bool = False) -> dict:
    now = _now()
    execute(
        "INSERT INTO memories(kind, key, value, source, pinned, created_at, updated_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (kind, key, value, source, 1 if pinned else 0, now, now),
    )
    if key:
        row = query_one("SELECT * FROM memories WHERE key = ? ORDER BY id DESC LIMIT 1", (key,))
    else:
        row = query_one("SELECT * FROM memories ORDER BY id DESC LIMIT 1")
    return row or {}


def list_memories(kind: str | None = None, search: str | None = None) -> list[dict]:
    sql = "SELECT * FROM memories WHERE 1=1"
    params: list[Any] = []
    if kind and kind != "all":
        sql += " AND kind = ?"
        params.append(kind)
    if search:
        sql += " AND (value LIKE ? OR IFNULL(key,'') LIKE ?)"
        params.extend([f"%{search}%", f"%{search}%"])
    sql += " ORDER BY pinned DESC, id DESC LIMIT 500"
    return query(sql, params)


def memory_stats() -> dict:
    rows = query("SELECT kind, COUNT(*) AS c FROM memories GROUP BY kind")
    total = sum(r["c"] for r in rows)
    return {"total": total, "by_kind": {r["kind"]: r["c"] for r in rows}}


def update_memory(mid: int, value: str | None = None, kind: str | None = None,
                  key: str | None = None, pinned: bool | None = None) -> None:
    row = query_one("SELECT * FROM memories WHERE id = ?", (mid,))
    if not row:
        return
    execute(
        "UPDATE memories SET value = ?, kind = ?, key = ?, pinned = ?, updated_at = ? "
        "WHERE id = ?",
        (
            value if value is not None else row["value"],
            kind if kind is not None else row["kind"],
            key if key is not None else row["key"],
            0 if pinned is False else (1 if pinned else row["pinned"]),
            _now(),
            mid,
        ),
    )


def delete_memory(mid: int) -> None:
    execute("DELETE FROM memories WHERE id = ?", (mid,))


def clear_memories() -> int:
    return execute("DELETE FROM memories")


def memory_context(limit: int = 20) -> str:
    """Pinned first, then most recent, for the system prompt."""
    rows = query(
        "SELECT kind, key, value FROM memories ORDER BY pinned DESC, id DESC LIMIT ?",
        (limit,),
    )
    if not rows:
        return ""
    return "\n".join(
        f"- [{r['kind']}]{' ' + r['key'] + ':' if r['key'] else ''} {r['value']}"
        for r in rows
    )


# ── automations ─────────────────────────────────────────────────────────────

def create_automation(title: str, action: dict, schedule: dict,
                      next_run: str | None) -> dict:
    aid = new_id()
    execute(
        "INSERT INTO automations(id, title, action, schedule, enabled, next_run, created_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (
            aid, title, json.dumps(action, ensure_ascii=False),
            json.dumps(schedule, ensure_ascii=False), 1, next_run, _now(),
        ),
    )
    return get_automation(aid)  # type: ignore[return-value]


def _shape_automation(row: dict) -> dict:
    for field in ("action", "schedule"):
        try:
            row[field] = json.loads(row[field])
        except (ValueError, TypeError):
            row[field] = {}
    row["enabled"] = bool(row["enabled"])
    return row


def get_automation(aid: str) -> dict | None:
    row = query_one("SELECT * FROM automations WHERE id = ?", (aid,))
    return _shape_automation(row) if row else None


def list_automations() -> list[dict]:
    rows = query("SELECT * FROM automations ORDER BY created_at DESC")
    return [_shape_automation(r) for r in rows]


def due_automations(now_iso: str) -> list[dict]:
    rows = query(
        "SELECT * FROM automations WHERE enabled = 1 AND next_run IS NOT NULL "
        "AND next_run <= ? ORDER BY next_run ASC",
        (now_iso,),
    )
    return [_shape_automation(r) for r in rows]


def update_automation(aid: str, **fields: Any) -> None:
    allowed = {"title", "action", "schedule", "enabled", "next_run", "last_run", "last_status"}
    sets, params = [], []
    for field, value in fields.items():
        if field not in allowed:
            continue
        if field in ("action", "schedule"):
            value = json.dumps(value, ensure_ascii=False)
        elif field == "enabled":
            value = 1 if value else 0
        sets.append(f"{field} = ?")
        params.append(value)
    if not sets:
        return
    params.append(aid)
    execute(f"UPDATE automations SET {', '.join(sets)} WHERE id = ?", params)


def delete_automation(aid: str) -> None:
    execute("DELETE FROM automation_runs WHERE automation_id = ?", (aid,))
    execute("DELETE FROM automations WHERE id = ?", (aid,))


def add_run(aid: str, status: str, output: str | None = None,
            error: str | None = None, started_at: str | None = None) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO automation_runs(automation_id, started_at, finished_at, status, "
            "output, error) VALUES(?,?,?,?,?,?)",
            (aid, started_at or _now(), _now(), status, output, error),
        )
        conn.commit()
        return int(cur.lastrowid or 0)


def list_runs(limit: int = 50, aid: str | None = None) -> list[dict]:
    if aid:
        return query(
            "SELECT r.*, a.title FROM automation_runs r "
            "LEFT JOIN automations a ON a.id = r.automation_id "
            "WHERE r.automation_id = ? ORDER BY r.id DESC LIMIT ?",
            (aid, limit),
        )
    return query(
        "SELECT r.*, a.title FROM automation_runs r "
        "LEFT JOIN automations a ON a.id = r.automation_id "
        "ORDER BY r.id DESC LIMIT ?",
        (limit,),
    )


def automation_stats() -> dict:
    total = query_one("SELECT COUNT(*) AS c FROM automations") or {}
    enabled = query_one("SELECT COUNT(*) AS c FROM automations WHERE enabled = 1") or {}
    runs = query_one("SELECT COUNT(*) AS c FROM automation_runs") or {}
    failed = query_one(
        "SELECT COUNT(*) AS c FROM automation_runs WHERE status = 'failed'"
    ) or {}
    return {
        "total": total.get("c", 0),
        "enabled": enabled.get("c", 0),
        "runs": runs.get("c", 0),
        "failed": failed.get("c", 0),
    }


# ── documents ───────────────────────────────────────────────────────────────

def add_document(doc_id: str, name: str, stored_path: str, extension: str,
                 size_bytes: int, char_count: int, text: str) -> dict:
    execute(
        "INSERT INTO documents(id, name, stored_path, extension, size_bytes, char_count, "
        "status, text, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (doc_id, name, stored_path, extension, size_bytes, char_count, "ready", text, _now()),
    )
    return get_document(doc_id) or {}


def get_document(doc_id: str) -> dict | None:
    return query_one("SELECT * FROM documents WHERE id = ?", (doc_id,))


def list_documents() -> list[dict]:
    return query(
        "SELECT id, name, extension, size_bytes, char_count, status, error, summary, "
        "created_at FROM documents ORDER BY created_at DESC"
    )


def set_document_summary(doc_id: str, summary: str) -> None:
    execute("UPDATE documents SET summary = ? WHERE id = ?", (summary, doc_id))


def delete_document(doc_id: str) -> dict | None:
    row = get_document(doc_id)
    execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    return row


def document_stats() -> dict:
    row = query_one(
        "SELECT COUNT(*) AS c, IFNULL(SUM(size_bytes),0) AS bytes FROM documents"
    ) or {}
    return {"count": row.get("c", 0), "bytes": row.get("bytes", 0)}


# ── meetings ───────────────────────────────────────────────────────────────

def create_meeting(
    title: str,
    platform: str,
    url: str,
    capture_mode: str = "auto",
    status: str = "active",
) -> dict:
    mid = uuid.uuid4().hex[:12]
    execute(
        "INSERT INTO meetings(id, title, platform, url, status, capture_mode, transcript, started_at) "
        "VALUES (?, ?, ?, ?, ?, ?, '', ?)",
        (mid, title, platform, url, status, capture_mode, _now()),
    )
    return get_meeting(mid) or {}


def get_meeting(meeting_id: str) -> dict | None:
    return query_one("SELECT * FROM meetings WHERE id = ?", (meeting_id,))


def list_meetings(limit: int = 40) -> list[dict]:
    return query(
        "SELECT * FROM meetings ORDER BY started_at DESC LIMIT ?",
        (limit,),
    )


def update_meeting(
    meeting_id: str,
    *,
    title: str | None = None,
    status: str | None = None,
    capture_mode: str | None = None,
    transcript: str | None = None,
    summary: str | None = None,
    error: str | None = None,
    ended: bool = False,
) -> dict | None:
    row = get_meeting(meeting_id)
    if not row:
        return None
    execute(
        "UPDATE meetings SET title=?, status=?, capture_mode=?, transcript=?, summary=?, error=?, ended_at=? "
        "WHERE id = ?",
        (
            row["title"] if title is None else title,
            row["status"] if status is None else status,
            row["capture_mode"] if capture_mode is None else capture_mode,
            row["transcript"] if transcript is None else transcript,
            row["summary"] if summary is None else summary,
            row["error"] if error is None else error,
            _now() if ended else row["ended_at"],
            meeting_id,
        ),
    )
    return get_meeting(meeting_id)


def append_meeting_transcript(meeting_id: str, chunk: str) -> dict | None:
    clean = (chunk or "").strip()
    if not clean:
        return get_meeting(meeting_id)
    row = get_meeting(meeting_id)
    if not row:
        return None
    existing = (row.get("transcript") or "").strip()
    combined = f"{existing}\n{clean}".strip() if existing else clean
    execute("UPDATE meetings SET transcript = ? WHERE id = ?", (combined, meeting_id))
    return get_meeting(meeting_id)


def delete_meeting(meeting_id: str) -> bool:
    return execute("DELETE FROM meetings WHERE id = ?", (meeting_id,)) > 0


# ── meta / migration ───────────────────────────────────────────────────────

def meta_get(key: str) -> str | None:
    row = query_one("SELECT value FROM meta WHERE key = ?", (key,))
    return row["value"] if row else None


def meta_set(key: str, value: str) -> None:
    execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def migrate_legacy_data() -> dict:
    """Import memories and reminders from the legacy JSON files exactly once.

    The legacy files are read only; nothing is modified or deleted.
    """
    report = {"facts_imported": 0, "reminders_imported": 0, "skipped": False}
    if meta_get("legacy_import_done") == "1":
        report["skipped"] = True
        return report

    facts_file = config.LEGACY_FACTS_FILE
    if facts_file.is_file():
        try:
            data = json.loads(facts_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for key, entry in data.items():
                    value = entry.get("value") if isinstance(entry, dict) else entry
                    if not value:
                        continue
                    if query_one("SELECT id FROM memories WHERE key = ?", (key,)):
                        continue
                    add_memory(str(value), kind="fact", key=key, source="legacy")
                    report["facts_imported"] += 1
        except (OSError, ValueError):
            pass

    reminders_file = config.LEGACY_REMINDERS_FILE
    if reminders_file.is_file():
        try:
            data = json.loads(reminders_file.read_text(encoding="utf-8"))
            for item in data if isinstance(data, list) else []:
                if not isinstance(item, dict) or item.get("done"):
                    continue
                title = item.get("message") or "Reminder"
                if query_one("SELECT id FROM automations WHERE title = ?", (title,)):
                    continue
                create_automation(
                    title,
                    {"type": "notify", "message": title},
                    {"type": "once", "at": item.get("datetime")},
                    item.get("datetime"),
                )
                report["reminders_imported"] += 1
        except (OSError, ValueError):
            pass

    meta_set("legacy_import_done", "1")
    return report
