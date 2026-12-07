"""HTTP API for the unified VERONICA application."""
from __future__ import annotations

import asyncio
import json
import os
import platform
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, File, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel

from . import __version__, automation, config, db, documents, metrics, providers, voice

router = APIRouter(prefix="/api")
BOOT_TIME = time.time()

# Provider status is expensive (network); cache briefly.
_status_cache: dict[str, tuple[float, dict]] = {}
STATUS_TTL = 12.0


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def _iso(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    return value


def _active() -> tuple[str, str]:
    settings = db.get_settings()
    return (
        str(settings.get("active_provider") or config.DEFAULT_PROVIDER),
        str(settings.get("active_model") or config.DEFAULT_MODEL),
    )


# ── health & status ─────────────────────────────────────────────────────────

@router.get("/health")
async def health():
    provider, model = _active()
    return {
        "status": "online",
        "app": config.APP_NAME,
        "ecosystem": config.APP_ECOSYSTEM,
        "version": __version__,
        "uptime_seconds": metrics.uptime_seconds(),
        "provider": provider,
        "model": model,
        "time": datetime.now().isoformat(timespec="seconds"),
    }


@router.get("/status")
async def system_status():
    """Component-by-component status. Each entry is a real probe result."""
    components: list[dict] = []

    try:
        db.query_one("SELECT 1 AS ok")
        components.append({"name": "Database", "status": "ok",
                           "detail": f"SQLite at {config.DB_PATH}", "group": "core"})
    except Exception as exc:
        components.append({"name": "Database", "status": "error",
                           "detail": str(exc), "group": "core"})

    components.append({
        "name": "Data directory", "status": "ok" if config.DATA_DIR.is_dir() else "error",
        "detail": str(config.DATA_DIR), "group": "core",
    })
    components.append({
        "name": "Documents directory",
        "status": "ok" if config.DOCUMENTS_DIR.is_dir() else "error",
        "detail": str(config.DOCUMENTS_DIR), "group": "core",
    })

    m = metrics.status()
    components.append({
        "name": "Metrics sampler",
        "status": "ok" if m["sampler_running"] else "warn",
        "detail": (f"{m['samples']} samples, every {m['sample_seconds']}s"
                   if m["available"] else "psutil is not installed"),
        "group": "system",
    })

    a = automation.status()
    components.append({
        "name": "Automation scheduler",
        "status": "ok" if a["running"] else "warn",
        "detail": f"@{a['tick_seconds']}s • last tick {a['last_tick'] or 'not yet'}",
        "group": "automation",
    })

    ollama = await _provider_status_cached("ollama")
    components.append({
        "name": "Ollama backend",
        "status": "ok" if ollama["status"] == "available" else "offline",
        "detail": ollama.get("detail") or config.OLLAMA_URL,
        "group": "models",
    })

    pranav = providers.pranav_status()
    components.append({
        "name": "PRANAV-LLM (experimental)",
        "status": "ok" if pranav["load_status"] == "loaded"
        else ("warn" if pranav["available"] else "offline"),
        "detail": (
            "loaded" if pranav["load_status"] == "loaded"
            else pranav["load_error"] or "not loaded — checkpoint verified"
            if pranav["available"] else pranav["details"].get("error") or "unavailable"
        ),
        "group": "models",
    })

    stt = voice.stt_status()
    components.append({
        "name": "Speech recognition",
        "status": "ok" if stt["available"] else "offline",
        "detail": stt["engine"] if stt["available"] else stt["error"] or "unavailable",
        "group": "voice",
    })

    tts = voice.tts_status()
    components.append({
        "name": "Speech synthesis",
        "status": "ok" if tts["available"] else "offline",
        "detail": (f"{len(tts['voices'])} system voice(s)"
                   if tts["available"] else tts.get("error") or "unavailable"),
        "group": "voice",
    })

    provider, model = _active()
    components.append({
        "name": "Active model", "status": "ok" if model else "warn",
        "detail": f"{provider} · {model}", "group": "models",
    })

    if any(c["status"] == "error" for c in components):
        overall = "degraded"
    elif any(c["status"] == "offline" for c in components):
        overall = "partial"
    else:
        overall = "healthy"

    return {
        "overall": overall,
        "components": components,
        "runtime": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "pid": os.getpid(),
            "host": config.HOST,
            "port": config.PORT,
            "started_at": datetime.fromtimestamp(BOOT_TIME).isoformat(timespec="seconds"),
            "uptime_seconds": metrics.uptime_seconds(),
            "version": __version__,
        },
        "automation": automation.status(),
        "metrics": metrics.status(),
    }


@router.get("/logs")
async def read_logs(lines: int = Query(120, ge=1, le=1000)):
    path = config.LOG_FILE
    if not path.is_file():
        return {"path": str(path), "lines": [], "exists": False}
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        raise HTTPException(500, f"Could not read the log file: {exc}") from exc
    return {"path": str(path), "lines": content[-lines:], "exists": True}


# ── models ──────────────────────────────────────────────────────────────────

async def _provider_status_cached(provider: str, force: bool = False) -> dict:
    cached = _status_cache.get(provider)
    now = time.monotonic()
    if cached and not force and now - cached[0] < STATUS_TTL:
        return cached[1]
    result = await providers.provider_status(provider)
    _status_cache[provider] = (now, result)
    return result


@router.get("/models")
async def get_models(full: bool = Query(False)):
    active_provider, active_model = _active()
    if full:
        statuses = await asyncio.gather(
            *(_provider_status_cached(p, force=True) for p in providers.ALL_PROVIDERS)
        )
    else:
        statuses = await asyncio.gather(
            *(_provider_status_cached(p) for p in providers.ALL_PROVIDERS)
        )
    for status in statuses:
        status["active"] = (
            status["provider"] == active_provider and status["status"] == "available"
        )
    return {
        "active": {"provider": active_provider, "model": active_model},
        "providers": statuses,
    }


@router.post("/models/active")
async def set_active_model(payload: dict = Body(...)):
    provider = str(payload.get("provider") or "").strip()
    model = str(payload.get("model") or "").strip()
    if provider not in providers.ALL_PROVIDERS:
        raise HTTPException(400, f"Unknown provider '{provider}'.")
    if not model:
        raise HTTPException(400, "A model id is required.")
    db.set_setting("active_provider", provider)
    db.set_setting("active_model", model)
    _status_cache.pop(provider, None)
    return {"ok": True, "active": {"provider": provider, "model": model}}


@router.post("/models/test")
async def test_model(payload: dict = Body(default={})):
    provider = str(payload.get("provider") or _active()[0])
    status = await _provider_status_cached(provider, force=True)
    return status


@router.get("/models/pranav")
async def pranav_model_info():
    return providers.pranav_status()


@router.post("/models/pranav/load")
async def pranav_load():
    status = await providers.load_pranav()
    return status


# ── conversations & chat ────────────────────────────────────────────────────

@router.get("/conversations")
async def conversations():
    return {"conversations": db.list_conversations()}


@router.post("/conversations")
async def create_conversation(payload: dict = Body(default={})):
    conversation = db.create_conversation(
        str(payload.get("title") or "New conversation"),
        str(payload.get("language") or "auto"),
    )
    return conversation


@router.patch("/conversations/{cid}")
async def patch_conversation(cid: str, payload: dict = Body(...)):
    if not db.get_conversation(cid):
        raise HTTPException(404, "Conversation not found.")
    if payload.get("title"):
        db.rename_conversation(cid, str(payload["title"]))
    return db.get_conversation(cid)


@router.delete("/conversations/{cid}")
async def remove_conversation(cid: str):
    if not db.get_conversation(cid):
        raise HTTPException(404, "Conversation not found.")
    db.delete_conversation(cid)
    return {"ok": True}


@router.get("/conversations/{cid}/messages")
async def conversation_messages(cid: str):
    conversation = db.get_conversation(cid)
    if not conversation:
        raise HTTPException(404, "Conversation not found.")
    return {"conversation": conversation, "messages": db.list_messages(cid)}


class ChatRequest(BaseModel):
    message: str = ""
    conversation_id: str | None = None
    language: str = "auto"
    provider: str | None = None
    model: str | None = None
    regenerate: bool = False


def _chat_messages(cid: str, user_text: str, language: str, settings: dict,
                   regenerate: bool) -> list[dict]:
    system = config.SYSTEM_PROMPT
    memory = db.memory_context()
    if memory:
        system += "\n\nThings you remember about the user:\n" + memory
    if language == "ta":
        system += "\nReply only in Tamil (Tamil script)."
    elif language == "en":
        system += "\nReply only in English."

    history = db.list_messages(cid)
    if regenerate:
        while history and history[-1]["role"] == "assistant":
            history.pop()
        if not user_text and history:
            user_text = next(
                (m["content"] for m in reversed(history) if m["role"] == "user"), ""
            )
    limit = int(settings.get("context_messages") or config.CONTEXT_MESSAGES)
    recent = history[-limit:] if limit > 0 else history
    messages = [{"role": "system", "content": system}]
    messages += [{"role": m["role"], "content": m["content"]} for m in recent]
    if user_text:
        messages.append({"role": "user", "content": user_text})
    return messages


@router.post("/chat/stream")
async def chat_stream(request: ChatRequest):
    text = (request.message or "").strip()
    if not text and not request.regenerate:
        raise HTTPException(400, "Message is empty.")

    settings = db.get_settings()
    provider, model = _active()
    if request.provider:
        provider = request.provider
    if request.model:
        model = request.model
    language = request.language or str(settings.get("chat_language") or "auto")

    conversation = db.get_conversation(request.conversation_id or "")
    if not conversation:
        title = (text or "Conversation")[:60]
        conversation = db.create_conversation(title, language)
    cid = conversation["id"]

    messages = _chat_messages(cid, text, language, settings, request.regenerate)
    if text and not request.regenerate:
        db.add_message(cid, "user", text)

    temperature = float(settings.get("temperature") or 0.7)

    async def event_stream():
        yield _sse({
            "type": "meta",
            "conversation_id": cid,
            "provider": provider,
            "model": model,
            "language": language,
        })
        started = time.perf_counter()
        collected: list[str] = []
        stats: dict = {}
        try:
            async for chunk in providers.stream_chat(
                provider, model, messages, temperature, stats
            ):
                collected.append(chunk)
                yield _sse({"type": "token", "content": chunk})
        except Exception as exc:
            yield _sse({"type": "error",
                        "error": f"{type(exc).__name__}: {exc}",
                        "provider": provider, "model": model})
            return

        latency_ms = int((time.perf_counter() - started) * 1000)
        answer = "".join(collected).strip()
        if not answer:
            yield _sse({"type": "error", "error": "The model returned an empty response.",
                        "provider": provider, "model": model})
            return

        tokens = stats.get("tokens")
        record = db.add_message(
            cid, "assistant", answer, model=model, provider=provider,
            latency_ms=latency_ms, tokens=tokens if isinstance(tokens, int) else None,
        )
        if settings.get("memory_autosave", True) and len(answer) > 0:
            _autosave_memory(text, answer)
        yield _sse({
            "type": "done",
            "message": record,
            "latency_ms": latency_ms,
            "tokens": tokens,
            "tokens_per_second": (
                round(tokens / (latency_ms / 1000), 1)
                if isinstance(tokens, int) and tokens and latency_ms else None
            ),
            "streaming": bool(stats.get("streaming", True)),
            "conversation": db.get_conversation(cid),
        })

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                 "Connection": "keep-alive"},
    )


def _autosave_memory(user_text: str, answer: str) -> None:
    """Store explicit, user-stated preferences only. Never invents memories."""
    import re

    patterns = [
        (r"\b(?:my name is|call me)\s+([A-Z][\w'.-]*(?:\s+[A-Z][\w'.-]*){0,2})", "name"),
        (r"\b(?:i live in|i am from|i'm from)\s+([A-Z][\w'.-]*(?:\s+[A-Z][\w'.-]*){0,2})", "location"),
        (r"\b(?:i work as|i am a|i'm a)\s+([a-z][\w\s-]{2,30})", "role"),
    ]
    for pattern, key in patterns:
        match = re.search(pattern, user_text)
        if match:
            existing = db.query_one("SELECT id FROM memories WHERE key = ?", (f"user_{key}",))
            if not existing:
                db.add_memory(match.group(1).strip(), kind="fact", key=f"user_{key}",
                              source="chat")


@router.post("/chat/complete")
async def chat_complete(payload: dict = Body(...)):
    """Non-streaming completion used by tools such as document Q&A."""
    prompt = str(payload.get("prompt") or "").strip()
    if not prompt:
        raise HTTPException(400, "Prompt is empty.")
    provider, model = _active()
    settings = db.get_settings()
    result = await providers.complete(
        provider, model,
        [{"role": "system", "content": config.SYSTEM_PROMPT},
         {"role": "user", "content": prompt}],
        float(settings.get("temperature") or 0.7),
    )
    return result


# ── memory ──────────────────────────────────────────────────────────────────

@router.get("/memory")
async def get_memories(kind: str = "all", q: str = ""):
    return {
        "memories": db.list_memories(kind, q or None),
        "stats": db.memory_stats(),
    }


@router.post("/memory")
async def create_memory(payload: dict = Body(...)):
    value = str(payload.get("value") or "").strip()
    if not value:
        raise HTTPException(400, "Memory text is required.")
    kind = str(payload.get("kind") or "fact")
    if kind not in ("fact", "preference", "note", "conversation"):
        raise HTTPException(400, "Kind must be fact, preference, note or conversation.")
    return db.add_memory(
        value, kind=kind, key=(payload.get("key") or None),
        source="manual", pinned=bool(payload.get("pinned")),
    )


@router.patch("/memory/{mid}")
async def patch_memory(mid: int, payload: dict = Body(...)):
    if not db.query_one("SELECT id FROM memories WHERE id = ?", (mid,)):
        raise HTTPException(404, "Memory not found.")
    db.update_memory(
        mid,
        value=payload.get("value"),
        kind=payload.get("kind"),
        key=payload.get("key"),
        pinned=payload.get("pinned") if "pinned" in payload else None,
    )
    return db.query_one("SELECT * FROM memories WHERE id = ?", (mid,))


@router.delete("/memory/{mid}")
async def delete_memory(mid: int):
    db.delete_memory(mid)
    return {"ok": True}


@router.delete("/memory")
async def clear_all_memories():
    removed = db.clear_memories()
    return {"ok": True, "removed": removed}


# ── automations ─────────────────────────────────────────────────────────────

@router.get("/automations")
async def get_automations():
    return {
        "automations": db.list_automations(),
        "runs": db.list_runs(40),
        "status": automation.status(),
        "notifications_supported": sys.platform == "win32",
    }


@router.post("/automations")
async def create_automation(payload: dict = Body(...)):
    title = str(payload.get("title") or "").strip()
    action = payload.get("action") or {}
    schedule = payload.get("schedule") or {}
    if not title:
        raise HTTPException(400, "A title is required.")
    if action.get("type") not in ("notify", "prompt"):
        raise HTTPException(400, "Action type must be 'notify' or 'prompt'.")
    if action.get("type") == "prompt" and not str(action.get("prompt") or "").strip():
        raise HTTPException(400, "A prompt action needs prompt text.")
    if action.get("type") == "notify" and not str(action.get("message") or "").strip():
        raise HTTPException(400, "A notification action needs a message.")
    try:
        next_run = automation.validate_schedule(schedule)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return db.create_automation(
        title, action, schedule,
        next_run.isoformat(timespec="seconds") if next_run else None,
    )


@router.patch("/automations/{aid}")
async def patch_automation(aid: str, payload: dict = Body(...)):
    current = db.get_automation(aid)
    if not current:
        raise HTTPException(404, "Automation not found.")
    fields: dict[str, Any] = {}
    if "title" in payload and payload["title"]:
        fields["title"] = str(payload["title"])
    if "enabled" in payload:
        fields["enabled"] = bool(payload["enabled"])
        if payload["enabled"]:
            next_run = automation.compute_next_run(current["schedule"])
            fields["next_run"] = next_run.isoformat(timespec="seconds") if next_run else None
        else:
            fields["next_run"] = None
    if "schedule" in payload:
        try:
            next_run = automation.validate_schedule(payload["schedule"] or {})
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        fields["schedule"] = payload["schedule"]
        fields["next_run"] = next_run.isoformat(timespec="seconds") if next_run else None
    if "action" in payload:
        fields["action"] = payload["action"]
    db.update_automation(aid, **fields)
    return db.get_automation(aid)


@router.delete("/automations/{aid}")
async def delete_automation(aid: str):
    if not db.get_automation(aid):
        raise HTTPException(404, "Automation not found.")
    db.delete_automation(aid)
    return {"ok": True}


@router.post("/automations/{aid}/run")
async def run_automation(aid: str):
    target = db.get_automation(aid)
    if not target:
        raise HTTPException(404, "Automation not found.")
    return await automation.execute_automation(target, trigger="manual")


@router.get("/automations/runs")
async def automation_history(limit: int = Query(60, ge=1, le=500),
                             automation_id: str | None = None):
    return {"runs": db.list_runs(limit, automation_id)}


# ── documents ───────────────────────────────────────────────────────────────

@router.get("/documents")
async def list_documents():
    return {"documents": db.list_documents(), "stats": db.document_stats(),
            "max_mb": config.MAX_UPLOAD_MB}


@router.post("/documents")
async def upload_document(file: UploadFile = File(...)):
    data = await file.read()
    if not data:
        raise HTTPException(400, "The uploaded file is empty.")
    try:
        extension = documents.validate(file.filename or "upload.txt", len(data))
    except documents.ExtractionError as exc:
        raise HTTPException(400, str(exc)) from exc

    doc_id = db.new_id()
    config.ensure_directories()
    stored_name = f"{doc_id}{extension}"
    stored_path = config.DOCUMENTS_DIR / stored_name
    try:
        stored_path.write_bytes(data)
    except OSError as exc:
        raise HTTPException(500, f"Could not store the file: {exc}") from exc

    try:
        text = await asyncio.to_thread(documents.extract_text, stored_path, extension)
    except documents.ExtractionError as exc:
        try:
            stored_path.unlink()
        except OSError:
            pass
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, f"Extraction failed: {exc}") from exc

    record = db.add_document(
        doc_id, file.filename or stored_name, str(stored_path), extension,
        len(data), len(text), text,
    )
    return {k: v for k, v in record.items() if k != "text"} | {"preview": text[:1500]}


@router.get("/documents/{doc_id}")
async def document_detail(doc_id: str):
    record = db.get_document(doc_id)
    if not record:
        raise HTTPException(404, "Document not found.")
    return record | {"preview": (record.get("text") or "")[:4000]}


@router.post("/documents/{doc_id}/summarize")
async def summarize_document(doc_id: str, payload: dict = Body(default={})):
    record = db.get_document(doc_id)
    if not record:
        raise HTTPException(404, "Document not found.")
    provider, model = _active()
    content = documents.context_for_model(record.get("text") or "")
    style = str(payload.get("style") or "bullet points")
    result = await providers.complete(
        provider, model,
        [
            {"role": "system", "content": config.SYSTEM_PROMPT},
            {"role": "user", "content": (
                f"Summarise the following document ({record['name']}) as {style}. "
                "Use only information present in the document.\n\n" + content
            )},
        ],
        0.3,
    )
    if not result["text"]:
        raise HTTPException(502, "The model returned an empty summary.")
    db.set_document_summary(doc_id, result["text"])
    return result | {"document": db.get_document(doc_id)}


@router.post("/documents/{doc_id}/ask")
async def ask_document(doc_id: str, payload: dict = Body(...)):
    record = db.get_document(doc_id)
    if not record:
        raise HTTPException(404, "Document not found.")
    question = str(payload.get("question") or "").strip()
    if not question:
        raise HTTPException(400, "A question is required.")
    provider, model = _active()
    content = documents.context_for_model(record.get("text") or "", question)
    result = await providers.complete(
        provider, model,
        [
            {"role": "system", "content": config.SYSTEM_PROMPT},
            {"role": "user", "content": (
                f"Document: {record['name']}\n\n{content}\n\n"
                f"Question: {question}\n\nAnswer using only the document above. "
                "If the document does not contain the answer, say so."
            )},
        ],
        0.2,
    )
    return result | {"question": question}


@router.delete("/documents/{doc_id}")
async def remove_document(doc_id: str):
    record = db.delete_document(doc_id)
    if not record:
        raise HTTPException(404, "Document not found.")
    try:
        Path(record["stored_path"]).unlink()
    except OSError:
        pass
    return {"ok": True}


# ── voice ───────────────────────────────────────────────────────────────────

@router.get("/voice/status")
async def voice_status():
    return voice.voice_status()


@router.post("/voice/transcribe")
async def transcribe(audio: UploadFile = File(...),
                     language: str = Query("auto"),
                     model: str | None = Query(None)):
    data = await audio.read()
    if not data:
        raise HTTPException(400, "No audio was received.")
    if len(data) > 25 * 1024 * 1024:
        raise HTTPException(413, "Audio clip is too large (25 MB limit).")
    try:
        result = await voice.transcribe(data, audio.filename or "clip.webm",
                                        language=language, size=model)
    except voice.SpeechError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, f"Transcription failed: {exc}") from exc
    return result


@router.post("/voice/speak")
async def speak(payload: dict = Body(...)):
    text = str(payload.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "Nothing to speak.")
    try:
        data, meta = await voice.synthesize(
            text, payload.get("voice_id") or None, payload.get("rate") or None
        )
    except voice.SpeechError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, f"Speech synthesis failed: {exc}") from exc
    headers = {
        "X-Speech-Chars": str(meta["chars"]),
        "Content-Disposition": 'inline; filename="veronica.wav"',
    }
    return Response(content=data, media_type="audio/wav", headers=headers)


# ── settings ────────────────────────────────────────────────────────────────

@router.get("/settings")
async def get_settings():
    settings = db.get_settings()
    key_status = []
    for provider in providers.ALL_PROVIDERS:
        if provider in providers.OPENAI_COMPATIBLE:
            env_name = providers.OPENAI_COMPATIBLE[provider]["key_env"]
            docs = providers.OPENAI_COMPATIBLE[provider]["docs"]
        elif provider == "gemini":
            env_name, docs = "GEMINI_API_KEY", "https://aistudio.google.com/app/apikey"
        elif provider == "anthropic":
            env_name, docs = "ANTHROPIC_API_KEY", "https://console.anthropic.com/settings/keys"
        else:
            env_name, docs = None, None
        key_status.append({
            "provider": provider,
            "label": providers.PROVIDER_LABELS.get(provider, provider),
            "env_var": env_name,
            "configured": providers.provider_configured(provider),
            "docs": docs,
            "requires_key": env_name is not None,
        })
    return {
        "settings": settings,
        "provider_keys": key_status,
        "env_file": str(config.BASE_DIR / ".env"),
        "data_dir": str(config.DATA_DIR),
    }


ALLOWED_SETTINGS = {
    "temperature": (float, 0.0, 2.0),
    "context_messages": (int, 1, 100),
    "chat_language": (str, None, None),
    "tts_voice": (str, None, None),
    "tts_rate": (int, 80, 400),
    "tts_auto_speak": (bool, None, None),
    "stt_model": (str, None, None),
    "memory_autosave": (bool, None, None),
    "show_illustrative_telemetry": (bool, None, None),
}


@router.patch("/settings")
async def update_settings(payload: dict = Body(...)):
    updated = {}
    for key, value in (payload or {}).items():
        if key not in ALLOWED_SETTINGS:
            continue
        caster, low, high = ALLOWED_SETTINGS[key]
        try:
            value = caster(value)
        except (TypeError, ValueError):
            raise HTTPException(400, f"Invalid value for {key}.") from None
        if low is not None and isinstance(value, (int, float)) and not (low <= value <= high):
            raise HTTPException(400, f"{key} must be between {low} and {high}.")
        if key == "chat_language" and value not in ("auto", "en", "ta"):
            raise HTTPException(400, "chat_language must be auto, en or ta.")
        if key == "stt_model" and value not in ("tiny", "base", "small", "medium"):
            raise HTTPException(400, "stt_model must be tiny, base, small or medium.")
        db.set_setting(key, value)
        updated[key] = value
    return {"ok": True, "updated": updated, "settings": db.get_settings()}


@router.get("/settings/export")
async def export_data():
    payload = {
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "app": config.APP_NAME,
        "version": __version__,
        "settings": db.get_settings(),
        "conversations": db.list_conversations(1000),
        "memories": db.list_memories(),
        "automations": db.list_automations(),
        "documents": db.list_documents(),
    }
    headers = {"Content-Disposition": 'attachment; filename="veronica-export.json"'}
    return Response(
        content=json.dumps(payload, ensure_ascii=False, indent=2),
        media_type="application/json", headers=headers,
    )


@router.post("/settings/clear")
async def clear_data(payload: dict = Body(...)):
    scope = str(payload.get("scope") or "")
    if payload.get("confirm") is not True:
        raise HTTPException(400, "Confirmation required.")
    if scope == "conversations":
        count = db.execute("DELETE FROM messages")
        count2 = db.execute("DELETE FROM conversations")
        return {"ok": True, "removed": {"messages": count, "conversations": count2}}
    if scope == "memories":
        return {"ok": True, "removed": {"memories": db.clear_memories()}}
    if scope == "automation_logs":
        return {"ok": True, "removed": {"runs": db.execute("DELETE FROM automation_runs")}}
    raise HTTPException(400, "Unknown scope.")


# ── metrics, telemetry, dashboard ───────────────────────────────────────────

@router.get("/system/metrics")
async def system_metrics():
    return {"current": metrics.latest(), "status": metrics.status()}


@router.get("/system/history")
async def system_history():
    return {"history": metrics.history(), "sample_seconds": metrics.SAMPLE_SECONDS}


@router.get("/analytics")
async def analytics():
    provider, model = _active()
    pranav = providers.pranav_status()
    return {
        "latency": db.latency_percentiles(),
        "conversations": db.conversation_stats(),
        "memory": db.memory_stats(),
        "automation": automation.status(),
        "documents": db.document_stats(),
        "active": {"provider": provider, "model": model},
        "pranav": {
            "load_status": pranav["load_status"],
            "load_seconds": pranav["load_seconds"],
            "last_generation_seconds": pranav["last_generation_seconds"],
            "generations": pranav["generations"],
            "parameters": pranav["details"].get("parameters"),
        },
        "metrics": metrics.status(),
        "uptime_seconds": metrics.uptime_seconds(),
    }


@router.get("/neural/telemetry")
async def neural_telemetry():
    provider, model = _active()
    settings = db.get_settings()
    pranav = providers.pranav_status()
    details = pranav["details"]
    last_answers = db.query(
        "SELECT latency_ms, tokens, created_at FROM messages "
        "WHERE role = 'assistant' AND latency_ms IS NOT NULL ORDER BY id DESC LIMIT 10"
    )
    tokens_per_second = None
    for row in last_answers:
        if row["tokens"] and row["latency_ms"]:
            tokens_per_second = round(row["tokens"] / (row["latency_ms"] / 1000), 1)
            break

    real_layers = None
    if provider == "pranav":
        real_layers = details.get("layers")

    return {
        "provider": provider,
        "model": model,
        "illustrative": True,
        "illustrative_note": (
            "The animated network is an illustration of the processing pipeline. "
            "Values marked 'live' below come from the running backend."
        ),
        "show_illustrative": bool(settings.get("show_illustrative_telemetry", True)),
        "live": {
            "active_model": f"{provider} · {model}",
            "model_loaded": pranav["load_status"] == "loaded" if provider == "pranav" else None,
            "provider_status": "unknown",
            "layer_count": real_layers,
            "parameters": details.get("parameters") if provider == "pranav" else None,
            "vocab_size": details.get("vocab_size") if provider == "pranav" else None,
            "device": "CPU" if provider == "pranav" else None,
            "last_latency_ms": last_answers[0]["latency_ms"] if last_answers else None,
            "tokens_per_second": tokens_per_second,
            "recent_inferences": len(last_answers),
            "steps": [
                {"key": "tokenize", "label": "Tokenisation",
                 "detail": "Text is split into tokens by the provider tokenizer."},
                {"key": "attention", "label": "Attention",
                 "detail": "Context is attended across the conversation window."},
                {"key": "ffn", "label": "Feed-forward",
                 "detail": "Per-token transformations produce the next distribution."},
                {"key": "detokenize", "label": "Detokenisation",
                 "detail": "Tokens are decoded back into text for the response."},
            ],
        },
    }


@router.get("/dashboard")
async def dashboard():
    provider, model = _active()
    ollama = await _provider_status_cached("ollama")
    pranav = providers.pranav_status()
    stt = voice.stt_status()
    tts = voice.tts_status()
    settings = db.get_settings()

    if provider == "ollama":
        active_status = ollama["status"]
        active_detail = ollama.get("detail")
    elif provider == "pranav":
        active_status = "available" if pranav["load_status"] == "loaded" else "not_loaded"
        active_detail = pranav.get("load_error") or pranav.get("note")
    else:
        configured = providers.provider_configured(provider)
        active_status = "available" if configured else "unconfigured"
        active_detail = (
            "key configured" if configured
            else "No API key is set for this provider"
        )

    return {
        "app": {
            "name": config.APP_NAME,
            "ecosystem": config.APP_ECOSYSTEM,
            "tagline": config.APP_TAGLINE,
            "version": __version__,
        },
        "active": {"provider": provider, "model": model,
                   "status": active_status, "detail": active_detail},
        "models": {
            "ollama": {"status": ollama["status"], "detail": ollama.get("detail"),
                       "latency_ms": ollama.get("latency_ms"),
                       "models": [m["id"] for m in ollama.get("models", [])][:12]},
            "pranav": {"load_status": pranav["load_status"], "available": pranav["available"],
                       "experimental": True, "load_error": pranav["load_error"]},
        },
        "chat": db.conversation_stats(),
        "latency": db.latency_percentiles(),
        "voice": {
            "stt_available": stt["available"], "stt_status": stt["status"],
            "stt_error": stt["error"],
            "tts_available": tts["available"], "tts_status": tts["status"],
            "tts_voices": len(tts.get("voices") or []),
            "tts_error": tts.get("error"),
            "tamil_voice": tts.get("tamil_voice_available"),
        },
        "memory": db.memory_stats(),
        "automation": automation.status(),
        "documents": db.document_stats(),
        "metrics": metrics.latest(),
        "uptime_seconds": metrics.uptime_seconds(),
        "settings": {"temperature": settings.get("temperature"),
                     "context_messages": settings.get("context_messages"),
                     "chat_language": settings.get("chat_language"),
                     "tts_auto_speak": settings.get("tts_auto_speak")},
        "recent_conversations": db.list_conversations(6),
    }
