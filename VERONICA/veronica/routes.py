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

from . import __version__, automation, config, db, documents, meeting, metrics, pc_control, persona, providers, voice, wake_service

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
    active_p = persona.active_persona()
    return {
        "status": "online",
        "app": active_p,
        "persona": active_p,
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

    wake = wake_service.get_wake_service().status()
    components.append({
        "name": "Wake-word listener",
        "status": "ok" if wake["running"] else ("warn" if wake["enabled"] else "offline"),
        "detail": (
            f"listening for {', '.join(wake.get('wake_words', [])[:3])}"
            if wake["running"]
            else (wake.get("error") or "disabled")
        ),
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
        config.reload_env()
        _status_cache.clear()
        providers._list_cache.clear()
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
    config.reload_env()
    provider = str(payload.get("provider") or _active()[0])
    providers._list_cache.pop(provider, None)
    status = await _provider_status_cached(provider, force=True)
    return status


@router.get("/models/pranav")
async def pranav_model_info():
    return providers.pranav_status(force=True)


@router.post("/models/pranav/load")
async def pranav_load():
    status = await providers.load_pranav(force=True)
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
    system = persona.system_prompt()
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
        if history and history[-1]["role"] == "user":
            last_user = history.pop()
            if not user_text:
                user_text = last_user["content"]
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
    if request.regenerate:
        db.delete_trailing_assistant_messages(cid)
    elif text:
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

        # Check PC control commands first when pc_control_enabled is true and not regenerating
        if text and settings.get("pc_control_enabled", True):
            pc_action, pc_args = pc_control.detect_pc_command(text)
            if pc_action:
                if pc_action == "attend_meeting":
                    st = await meeting.get_manager().start_meeting(
                        str(pc_args.get("url") or text),
                        title=pc_args.get("title"),
                    )
                    m = st.get("meeting") or {}
                    answer = (
                        f"Attending **{m.get('title') or pc_args.get('url')}** (`{m.get('platform')}`). "
                        f"Audio listener: `{st.get('audio_source')}`. Auto-mute enabled. "
                        "Use **Meetings** or say **summarize the meeting** when ready."
                    )
                elif pc_action == "leave_meeting":
                    ended = await meeting.get_manager().stop_active_meeting(mark_completed=True)
                    answer = (
                        f"Left **{ended['title']}**. Transcript saved ({len((ended.get('transcript') or '').splitlines())} lines)."
                        if ended else "No active meeting session is running."
                    )
                elif pc_action == "summarize_meeting":
                    try:
                        summary_row = await meeting.get_manager().summarize_meeting(save_to_memory=True)
                        answer = str(summary_row.get("summary") or "Summary completed.")
                    except Exception as exc:
                        answer = f"Cannot summarize meeting yet: {exc}"
                else:
                    pc_res = await asyncio.to_thread(pc_control.execute_pc_command, pc_action, pc_args)
                    answer = str(pc_res.get("result") or "Done.")
                yield _sse({"type": "token", "content": answer})
                latency_ms = int((time.perf_counter() - started) * 1000)
                record = db.add_message(
                    cid, "assistant", answer, model=f"pc:{pc_action}", provider="pc_control",
                    latency_ms=latency_ms, tokens=None,
                )
                yield _sse({
                    "type": "done",
                    "message": record,
                    "latency_ms": latency_ms,
                    "tokens": None,
                    "tokens_per_second": None,
                    "streaming": False,
                    "pc_action": pc_action,
                    "conversation": db.get_conversation(cid),
                })
                return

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
            val = match.group(1).strip()
            existing = db.query_one("SELECT id, value FROM memories WHERE key = ?", (f"user_{key}",))
            if not existing:
                db.add_memory(val, kind="fact", key=f"user_{key}", source="chat")
            elif existing.get("value") != val:
                db.update_memory(existing["id"], value=val)
    remember_match = re.match(r"^\s*remember\s+(?:that\s+)?(.+)$", user_text.strip(), re.IGNORECASE)
    if remember_match:
        fact = remember_match.group(1).strip().rstrip(".")
        if len(fact) >= 3:
            db.add_memory(fact, kind="fact", source="chat")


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
        [{"role": "system", "content": persona.system_prompt()},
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
            {"role": "system", "content": persona.system_prompt()},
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
            {"role": "system", "content": persona.system_prompt()},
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
            text,
            payload.get("voice_id") or None,
            payload.get("rate") or None,
            profile=payload.get("profile") or None,
            provider=payload.get("provider") or None,
            tts_mode=payload.get("tts_mode") or None,
            audio_processing=payload.get("audio_processing")
            if isinstance(payload.get("audio_processing"), dict)
            else None,
        )
    except voice.SpeechError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, f"Speech synthesis failed: {exc}") from exc
    headers = {
        "X-Speech-Chars": str(meta["chars"]),
        "X-Voice-Profile": str(meta.get("profile") or "VERONICA"),
        "X-TTS-Provider": str(meta.get("provider") or "veronica"),
        "X-TTS-Fallback-Used": "true" if meta.get("fallback_used") else "false",
        "Content-Disposition": 'inline; filename="veronica.wav"',
    }
    return Response(content=data, media_type="audio/wav", headers=headers)


# ── pc control & wake word ─────────────────────────────────────────────────

@router.get("/pc/tools")
async def list_pc_tools():
    return {
        "enabled": bool(db.get_setting("pc_control_enabled", True)),
        "capabilities": pc_control.list_pc_capabilities(),
    }


@router.post("/pc/execute")
async def execute_pc(payload: dict = Body(...)):
    if not db.get_setting("pc_control_enabled", True):
        raise HTTPException(403, "PC control is disabled in Settings.")
    action = str(payload.get("action") or "").strip()
    text = str(payload.get("text") or "").strip()
    args = payload.get("args") if isinstance(payload.get("args"), dict) else {}
    if not action and text:
        detected_action, detected_args = pc_control.detect_pc_command(text)
        if not detected_action:
            raise HTTPException(400, "No PC control command recognized in text.")
        action, args = detected_action, detected_args
    if not action:
        raise HTTPException(400, "Provide 'action' or 'text'.")
    res = await asyncio.to_thread(pc_control.execute_pc_command, action, args)
    return res


@router.get("/wake/status")
async def wake_status():
    return wake_service.get_wake_service().status()


@router.post("/wake/toggle")
async def wake_toggle(payload: dict = Body(...)):
    enabled = bool(payload.get("enabled"))
    if payload.get("persist", True):
        db.set_setting("wake_word_enabled", enabled)
    svc = wake_service.get_wake_service()
    if enabled:
        return svc.start(asyncio.get_running_loop())
    return svc.stop()


@router.post("/wake/trigger")
async def wake_trigger(payload: dict = Body(default={})):
    command = payload.get("command")
    speak_reply = bool(payload.get("speak_reply", True))
    svc = wake_service.get_wake_service()
    return await asyncio.to_thread(svc.trigger_wake, command, speak_reply=speak_reply)


@router.get("/voice/config")
async def get_voice_config():
    mgr = voice.get_voice_manager()
    return {
        "config": mgr.get_config(),
        "profiles": mgr.list_profiles(),
        "providers": mgr.provider_statuses(),
    }


@router.patch("/voice/config")
async def patch_voice_config(payload: dict = Body(...)):
    mgr = voice.get_voice_manager()
    try:
        updated = mgr.update_config(payload or {})
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "config": updated, "status": mgr.tts_status()}


@router.post("/voice/profile")
async def set_voice_profile(payload: dict = Body(...)):
    profile = str(payload.get("profile") or "").strip().upper()
    if profile not in voice.PROFILE_NAMES:
        raise HTTPException(
            400,
            f"Unknown voice profile '{profile}'. Expected one of {', '.join(voice.PROFILE_NAMES)}.",
        )
    mgr = voice.get_voice_manager()
    updated = mgr.set_profile(profile)
    if profile in persona.VALID_PERSONAS:
        db.set_setting("assistant_persona", profile)
    return {
        "ok": True,
        "profile": updated["active_profile"],
        "persona": persona.active_persona(),
        "config": updated,
        "status": mgr.tts_status(),
    }


@router.post("/persona")
async def set_persona(payload: dict = Body(...)):
    target = str(payload.get("persona") or "").strip().upper()
    if target not in persona.VALID_PERSONAS:
        raise HTTPException(400, f"Persona must be one of {', '.join(persona.VALID_PERSONAS)}.")
    db.set_setting("assistant_persona", target)
    mgr = voice.get_voice_manager()
    updated = mgr.set_profile(target)
    return {"ok": True, "persona": target, "profile": updated["active_profile"], "config": updated}


@router.post("/voice/test")
async def test_voice(payload: dict = Body(default={})):
    mgr = voice.get_voice_manager()
    cfg = mgr.get_config()
    target_profile = str(payload.get("profile") or cfg["active_profile"]).strip().upper()
    if target_profile not in voice.PROFILE_NAMES:
        raise HTTPException(400, f"Unknown voice profile '{target_profile}'.")
    prof_obj = voice.get_profile(target_profile)
    text = str(payload.get("text") or "").strip() or prof_obj.sample_text
    try:
        data, meta = await voice.synthesize(
            text,
            payload.get("voice_id") or None,
            payload.get("rate") or None,
            profile=target_profile,
            provider=payload.get("provider") or None,
            tts_mode=payload.get("tts_mode") or None,
            audio_processing=payload.get("audio_processing")
            if isinstance(payload.get("audio_processing"), dict)
            else None,
        )
    except voice.SpeechError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, f"Voice test failed: {exc}") from exc
    headers = {
        "X-Speech-Chars": str(meta["chars"]),
        "X-Voice-Profile": str(meta.get("profile") or target_profile),
        "X-TTS-Provider": str(meta.get("provider") or "veronica"),
        "X-TTS-Fallback-Used": "true" if meta.get("fallback_used") else "false",
        "Content-Disposition": 'inline; filename="voice-test.wav"',
    }
    return Response(content=data, media_type="audio/wav", headers=headers)


# ── pc control & wake word ─────────────────────────────────────────────────

@router.get("/pc/tools")
async def list_pc_tools():
    return {
        "enabled": bool(db.get_setting("pc_control_enabled", True)),
        "capabilities": pc_control.list_pc_capabilities(),
    }


@router.post("/pc/execute")
async def execute_pc(payload: dict = Body(...)):
    if not db.get_setting("pc_control_enabled", True):
        raise HTTPException(403, "PC control is disabled in Settings.")
    action = str(payload.get("action") or "").strip()
    text = str(payload.get("text") or "").strip()
    args = payload.get("args") if isinstance(payload.get("args"), dict) else {}
    if not action and text:
        detected_action, detected_args = pc_control.detect_pc_command(text)
        if not detected_action:
            raise HTTPException(400, "No PC control command recognized in text.")
        action, args = detected_action, detected_args
    if not action:
        raise HTTPException(400, "Provide 'action' or 'text'.")
    res = await asyncio.to_thread(pc_control.execute_pc_command, action, args)
    return res


@router.get("/wake/status")
async def wake_status():
    return wake_service.get_wake_service().status()


@router.post("/wake/toggle")
async def wake_toggle(payload: dict = Body(...)):
    enabled = bool(payload.get("enabled"))
    if payload.get("persist", True):
        db.set_setting("wake_word_enabled", enabled)
    svc = wake_service.get_wake_service()
    if enabled:
        return svc.start(asyncio.get_running_loop())
    return svc.stop()


@router.post("/wake/trigger")
async def wake_trigger(payload: dict = Body(default={})):
    command = payload.get("command")
    speak_reply = bool(payload.get("speak_reply", True))
    svc = wake_service.get_wake_service()
    return await asyncio.to_thread(svc.trigger_wake, command, speak_reply=speak_reply)


# ── settings ────────────────────────────────────────────────────────────────

@router.get("/settings")
async def get_settings():
    config.reload_env()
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
    voice_provider_keys = [
        {
            "provider": "elevenlabs",
            "label": "ElevenLabs (Cloud TTS)",
            "env_var": "ELEVENLABS_API_KEY",
            "configured": bool(os.getenv("ELEVENLABS_API_KEY", "").strip()),
            "docs": "https://elevenlabs.io/app/settings/api-keys",
            "requires_key": True,
        },
        {
            "provider": "openai_tts",
            "label": "OpenAI TTS (Cloud TTS)",
            "env_var": "OPENAI_API_KEY",
            "configured": bool(os.getenv("OPENAI_API_KEY", "").strip()),
            "docs": "https://platform.openai.com/api-keys",
            "requires_key": True,
        },
    ]
    return {
        "settings": settings,
        "provider_keys": key_status,
        "voice_provider_keys": voice_provider_keys,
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
    "assistant_persona": (str, None, None),
    "voice_profile": (str, None, None),
    "tts_mode": (str, None, None),
    "tts_preferred_provider": (str, None, None),
    "wake_word_enabled": (bool, None, None),
    "wake_open_ui": (bool, None, None),
    "pc_control_enabled": (bool, None, None),
    "stt_model": (str, None, None),
    "memory_autosave": (bool, None, None),
    "show_illustrative_telemetry": (bool, None, None),
}


@router.patch("/settings")
async def update_settings(payload: dict = Body(...)):
    updated = {}
    voice_patch: dict[str, Any] = {}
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
        if key == "assistant_persona":
            value = value.strip().upper()
            if value not in persona.VALID_PERSONAS:
                raise HTTPException(400, f"assistant_persona must be one of {', '.join(persona.VALID_PERSONAS)}.")
        if key == "voice_profile":
            value = value.strip().upper()
            if value not in voice.PROFILE_NAMES:
                raise HTTPException(400, f"voice_profile must be one of {', '.join(voice.PROFILE_NAMES)}.")
            voice_patch["active_profile"] = value
            if value in persona.VALID_PERSONAS and "assistant_persona" not in (payload or {}):
                db.set_setting("assistant_persona", value)
                updated["assistant_persona"] = value
        if key == "tts_mode":
            value = value.strip().lower()
            if value not in ("hybrid", "offline", "cloud", "veronica"):
                raise HTTPException(400, "tts_mode must be hybrid, offline, cloud or veronica.")
            voice_patch["tts_mode"] = value
        if key == "tts_preferred_provider":
            value = value.strip().lower()
            if value not in ("offline", "cloud", "veronica"):
                raise HTTPException(400, "tts_preferred_provider must be offline, cloud or veronica.")
            voice_patch["preferred_provider"] = value
        db.set_setting(key, value)
        updated[key] = value
    if "wake_words" in (payload or {}) and isinstance(payload["wake_words"], list):
        cleaned = [str(w).strip().lower() for w in payload["wake_words"] if str(w).strip()]
        if cleaned:
            db.set_setting("wake_words", cleaned)
            updated["wake_words"] = cleaned
    if "wake_word_enabled" in updated or "wake_words" in updated:
        svc = wake_service.get_wake_service()
        if db.get_setting("wake_word_enabled", True):
            svc.stop()
            svc.start(asyncio.get_running_loop())
        else:
            svc.stop()
    if voice_patch:
        voice.get_voice_manager().update_config(voice_patch)
    return {"ok": True, "updated": updated, "settings": db.get_settings()}


ALLOWED_KEY_ENV_VARS = {
    "GROQ_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "ANTHROPIC_API_KEY",
    "ELEVENLABS_API_KEY",
}


def _upsert_env_var(env_path: Path, key: str, value: str) -> None:
    lines: list[str] = []
    if env_path.is_file():
        lines = env_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    out: list[str] = []
    replaced = False
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k, _, _ = stripped.partition("=")
            if k.strip() == key:
                if value:
                    out.append(f"{key}={value}")
                replaced = True
                continue
        out.append(line)
    if not replaced and value:
        out.append(f"{key}={value}")
    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(out) + "\n", encoding="utf-8")


@router.post("/settings/keys")
async def save_provider_key(payload: dict = Body(...)):
    env_var = str(payload.get("env_var") or "").strip().upper()
    api_key = str(payload.get("api_key") or "").strip().strip('"').strip("'")
    if api_key.lower().startswith("bearer "):
        api_key = api_key[7:].strip()
    if api_key.startswith(f"{env_var}="):
        api_key = api_key[len(env_var) + 1 :].strip().strip('"').strip("'")
    if env_var not in ALLOWED_KEY_ENV_VARS:
        raise HTTPException(400, f"Unsupported environment variable '{env_var}'.")
    if any(ch in api_key for ch in ("\r", "\n")):
        raise HTTPException(400, "API key cannot contain newlines.")

    env_path = config.BASE_DIR / ".env"
    _upsert_env_var(env_path, env_var, api_key)
    if api_key:
        os.environ[env_var] = api_key
    else:
        os.environ.pop(env_var, None)

    _status_cache.clear()
    providers._list_cache.clear()
    return {
        "ok": True,
        "env_var": env_var,
        "configured": bool(api_key),
    }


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

    active_p = persona.active_persona()
    return {
        "app": {
            "name": active_p,
            "persona": active_p,
            "ecosystem": config.APP_ECOSYSTEM,
            "tagline": "Autonomous Intelligence • Order • Precision" if active_p == "ULTRON" else config.APP_TAGLINE,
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
            "voice_profile": tts.get("active_profile", "VERONICA"),
            "tts_mode": tts.get("tts_mode", "hybrid"),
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


# ── meetings (Google Meet & Zoom attendant + summary) ───────────────────────

@router.get("/meetings")
async def list_meetings_route():
    return {
        "meetings": db.list_meetings(),
        "status": meeting.get_manager().status(),
    }


@router.get("/meetings/status")
async def meeting_status_route():
    return meeting.get_manager().status()


@router.post("/meetings/join")
async def join_meeting_route(payload: dict = Body(...)):
    url = str(payload.get("url") or "").strip()
    if not url:
        raise HTTPException(400, "A Google Meet or Zoom URL/ID is required.")
    title = str(payload.get("title") or "").strip() or None
    capture_mode = str(payload.get("capture_mode") or "auto")
    auto_mute = bool(payload.get("auto_mute", True))
    try:
        return await meeting.get_manager().start_meeting(
            url, title=title, capture_mode=capture_mode, auto_mute=auto_mute
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/meetings/leave")
async def leave_meeting_route(payload: dict = Body(default={})):
    ended = await meeting.get_manager().stop_active_meeting(mark_completed=True)
    if not ended:
        return {"ok": True, "meeting": None, "note": "No active meeting."}
    if payload.get("summarize") and (ended.get("transcript") or "").strip():
        try:
            ended = await meeting.get_manager().summarize_meeting(ended["id"], save_to_memory=bool(payload.get("save_to_memory")))
        except Exception:
            pass
    return {"ok": True, "meeting": ended}


@router.get("/meetings/{mid}")
async def get_meeting_route(mid: str):
    row = db.get_meeting(mid)
    if not row:
        raise HTTPException(404, "Meeting not found.")
    return row


@router.post("/meetings/{mid}/transcript")
async def update_meeting_transcript_route(mid: str, payload: dict = Body(...)):
    if not db.get_meeting(mid):
        raise HTTPException(404, "Meeting not found.")
    text = str(payload.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "Transcript text cannot be empty.")
    if payload.get("append", True):
        updated = db.append_meeting_transcript(mid, text)
    else:
        updated = db.update_meeting(mid, transcript=text)
    return updated


@router.post("/meetings/{mid}/audio")
async def upload_meeting_audio_route(mid: str, audio: UploadFile = File(...)):
    if not db.get_meeting(mid):
        raise HTTPException(404, "Meeting not found.")
    data = await audio.read()
    if not data:
        raise HTTPException(400, "Audio file is empty.")
    try:
        res = await voice.transcribe(data, audio.filename or "meeting.wav")
    except voice.SpeechError as exc:
        raise HTTPException(503, str(exc)) from exc
    text = (res.get("text") or "").strip()
    if text:
        db.append_meeting_transcript(mid, text)
    return {"meeting": db.get_meeting(mid), "transcription": res}


@router.post("/meetings/{mid}/summarize")
async def summarize_meeting_route(mid: str, payload: dict = Body(default={})):
    try:
        updated = await meeting.get_manager().summarize_meeting(
            mid, save_to_memory=bool(payload.get("save_to_memory", False))
        )
        return {"ok": True, "meeting": updated}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.delete("/meetings/{mid}")
async def delete_meeting_route(mid: str):
    if not db.delete_meeting(mid):
        raise HTTPException(404, "Meeting not found.")
    return {"ok": True}
