"""Model providers for VERONICA.

The existing Ollama integration is preserved and remains the default. Cloud
providers are enabled only when their API key is present in the environment.
PRANAV-LLM is integrated strictly as experimental: status is reported from a
real load attempt, never assumed.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, AsyncIterator

import httpx

from . import config

REQUEST_TIMEOUT = httpx.Timeout(connect=5.0, read=180.0, write=30.0, pool=5.0)

# ── provider metadata ───────────────────────────────────────────────────────

OPENAI_COMPATIBLE = {
    "groq": {
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "key_env": "GROQ_API_KEY",
        "docs": "https://console.groq.com/keys",
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "key_env": "OPENAI_API_KEY",
        "docs": "https://platform.openai.com/api-keys",
    },
    "openrouter": {
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "key_env": "OPENROUTER_API_KEY",
        "docs": "https://openrouter.ai/keys",
    },
}

PROVIDER_LABELS = {
    "ollama": "Ollama (local)",
    "pranav": "PRANAV-LLM (local, experimental)",
    "gemini": "Google Gemini",
    "anthropic": "Anthropic Claude",
    **{k: v["label"] for k, v in OPENAI_COMPATIBLE.items()},
}

_list_cache: dict[str, tuple[float, list[dict]]] = {}
CACHE_TTL = 20.0


class ProviderError(RuntimeError):
    """A provider call failed. The message is shown to the user as-is."""


def _key(name: str) -> str:
    raw = os.getenv(name, "").strip().strip('"').strip("'")
    if raw.lower().startswith("bearer "):
        raw = raw[7:].strip()
    if raw.startswith(f"{name}="):
        raw = raw[len(name) + 1 :].strip().strip('"').strip("'")
    return raw


def _extract_http_error(response: httpx.Response, label: str) -> str:
    detail = f"HTTP {response.status_code}"
    try:
        payload = response.json()
        if isinstance(payload, dict):
            err = payload.get("error")
            if isinstance(err, dict) and err.get("message"):
                detail = f"HTTP {response.status_code}: {err['message']}"
            elif isinstance(err, str) and err:
                detail = f"HTTP {response.status_code}: {err}"
            elif payload.get("message"):
                detail = f"HTTP {response.status_code}: {payload['message']}"
    except Exception:
        pass
    return f"{label} key/request failed ({detail})"


# ── Ollama ──────────────────────────────────────────────────────────────────

def _ollama_candidate_urls() -> list[str]:
    urls = [config.OLLAMA_URL]
    if "127.0.0.1" in config.OLLAMA_URL:
        urls.append(config.OLLAMA_URL.replace("127.0.0.1", "localhost"))
    elif "localhost" in config.OLLAMA_URL:
        urls.append(config.OLLAMA_URL.replace("localhost", "127.0.0.1"))
    return list(dict.fromkeys(urls))


async def _ollama_tags() -> list[dict]:
    last_exc: Exception | None = None
    payload: dict[str, Any] = {}
    for base_url in _ollama_candidate_urls():
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                response = await client.get(f"{base_url}/api/tags")
                response.raise_for_status()
                payload = response.json()
                break
        except httpx.ConnectError as exc:
            last_exc = exc
            continue
    else:
        raise ProviderError(
            f"Ollama is not running at {config.OLLAMA_URL} (launch Ollama or run 'ollama serve')."
        ) from last_exc
    models = []
    for item in payload.get("models", []):
        details = item.get("details") or {}
        models.append(
            {
                "id": item.get("name"),
                "label": item.get("name"),
                "size_bytes": item.get("size"),
                "modified_at": item.get("modified_at"),
                "family": details.get("family"),
                "parameter_size": details.get("parameter_size"),
                "quantization": details.get("quantization_level"),
                "provider": "ollama",
            }
        )
    return models


async def _stream_ollama(model: str, messages: list[dict], temperature: float,
                         stats: dict | None) -> AsyncIterator[str]:
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "options": {"temperature": temperature},
    }
    last_exc: Exception | None = None
    for base_url in _ollama_candidate_urls():
        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
                async with client.stream(
                    "POST", f"{base_url}/api/chat", json=payload
                ) as response:
                    if response.status_code >= 400:
                        body = (await response.aread()).decode("utf-8", "ignore")
                        raise ProviderError(f"Ollama returned {response.status_code}: {body[:300]}")
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            chunk = json.loads(line)
                        except ValueError:
                            continue
                        if chunk.get("error"):
                            raise ProviderError(f"Ollama error: {chunk['error']}")
                        content = (chunk.get("message") or {}).get("content")
                        if content:
                            yield content
                        if chunk.get("done"):
                            if stats is not None:
                                stats["tokens"] = chunk.get("eval_count")
                                stats["prompt_tokens"] = chunk.get("prompt_eval_count")
                                stats["eval_duration_ns"] = chunk.get("eval_duration")
                                stats["done_reason"] = chunk.get("done_reason")
                            break
            last_exc = None
            break
        except httpx.ConnectError as exc:
            last_exc = exc
            continue
    if last_exc is not None:
        raise ProviderError(
            f"Ollama is not running at {config.OLLAMA_URL} (launch Ollama or run 'ollama serve')."
        ) from last_exc
    if stats is not None:
        stats.setdefault("streaming", True)


# ── OpenAI-compatible providers ─────────────────────────────────────────────

async def _openai_models(name: str) -> list[dict]:
    meta = OPENAI_COMPATIBLE[name]
    key = _key(meta["key_env"])
    if not key:
        raise ProviderError(f"{meta['key_env']} is not set")
    async with httpx.AsyncClient(timeout=8.0) as client:
        response = await client.get(
            f"{meta['base_url']}/models",
            headers={"Authorization": f"Bearer {key}"},
        )
        if response.status_code >= 400:
            raise ProviderError(_extract_http_error(response, meta["label"]))
        payload = response.json()
    models = []
    for item in payload.get("data", []):
        models.append(
            {
                "id": item.get("id"),
                "label": item.get("id"),
                "owned_by": item.get("owned_by"),
                "provider": name,
            }
        )
    return models


async def _stream_openai(name: str, model: str, messages: list[dict],
                         temperature: float, stats: dict | None) -> AsyncIterator[str]:
    meta = OPENAI_COMPATIBLE[name]
    key = _key(meta["key_env"])
    if not key:
        raise ProviderError(f"{meta['key_env']} is not set")
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "stream": True,
    }
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        async with client.stream(
            "POST",
            f"{meta['base_url']}/chat/completions",
            json=payload,
            headers={"Authorization": f"Bearer {key}"},
        ) as response:
            if response.status_code >= 400:
                body = (await response.aread()).decode("utf-8", "ignore")
                raise ProviderError(
                    f"{meta['label']} returned {response.status_code}: {body[:300]}"
                )
            async for line in response.aiter_lines():
                line = line.strip()
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except ValueError:
                    continue
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content")
                if content:
                    yield content
                if choices[0].get("finish_reason") and stats is not None:
                    stats["done_reason"] = choices[0]["finish_reason"]
    if stats is not None:
        usage = None
        stats.setdefault("streaming", True)


# ── Gemini ──────────────────────────────────────────────────────────────────

async def _gemini_models() -> list[dict]:
    key = _key("GEMINI_API_KEY") or _key("GOOGLE_API_KEY")
    if not key:
        raise ProviderError("GEMINI_API_KEY is not set")
    async with httpx.AsyncClient(timeout=8.0) as client:
        # The key travels in a header so it never appears in request URLs or logs.
        response = await client.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": key},
        )
        if response.status_code >= 400:
            detail = f"HTTP {response.status_code}"
            try:
                err_obj = (response.json() or {}).get("error") or {}
                if err_obj.get("message"):
                    detail = f"HTTP {response.status_code}: {err_obj['message']}"
            except Exception:
                pass
            raise ProviderError(f"Gemini key check failed ({detail})")
        payload = response.json()
    models = []
    unusable = ("tts", "embedding", "imagen", "image", "audio", "live", "veo")
    for item in payload.get("models", []):
        methods = item.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            continue
        identifier = item.get("name", "").replace("models/", "")
        if any(word in identifier.lower() for word in unusable):
            continue
        models.append(
            {
                "id": identifier,
                "label": item.get("displayName") or item.get("name"),
                "provider": "gemini",
                "input_token_limit": item.get("inputTokenLimit"),
            }
        )
    return models


def _gemini_payload(messages: list[dict], temperature: float) -> dict:
    contents, system_parts = [], []
    for message in messages:
        if message["role"] == "system":
            system_parts.append(message["content"])
            continue
        contents.append(
            {
                "role": "model" if message["role"] == "assistant" else "user",
                "parts": [{"text": message["content"]}],
            }
        )
    payload: dict[str, Any] = {
        "contents": contents,
        "generationConfig": {"temperature": temperature},
    }
    if system_parts:
        payload["systemInstruction"] = {"parts": [{"text": "\n".join(system_parts)}]}
    return payload


async def _stream_gemini(model: str, messages: list[dict], temperature: float,
                         stats: dict | None) -> AsyncIterator[str]:
    key = _key("GEMINI_API_KEY") or _key("GOOGLE_API_KEY")
    if not key:
        raise ProviderError("GEMINI_API_KEY is not set")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:streamGenerateContent"
    )
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        async with client.stream(
            "POST", url,
            params={"alt": "sse"},
            headers={"x-goog-api-key": key},
            json=_gemini_payload(messages, temperature),
        ) as response:
            if response.status_code >= 400:
                body = (await response.aread()).decode("utf-8", "ignore")
                raise ProviderError(f"Gemini returned {response.status_code}: {body[:300]}")
            async for line in response.aiter_lines():
                line = line.strip()
                if not line or not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if raw == "[DONE]":
                    break
                try:
                    chunk = json.loads(raw)
                except ValueError:
                    continue
                for candidate in chunk.get("candidates", []):
                    for part in (candidate.get("content") or {}).get("parts", []):
                        if part.get("thought"):
                            continue
                        text = part.get("text")
                        if text:
                            yield text
    if stats is not None:
        stats.setdefault("streaming", True)


# ── Anthropic ───────────────────────────────────────────────────────────────

async def _anthropic_models() -> list[dict]:
    key = _key("ANTHROPIC_API_KEY")
    if not key:
        raise ProviderError("ANTHROPIC_API_KEY is not set")
    async with httpx.AsyncClient(timeout=8.0) as client:
        response = await client.get(
            "https://api.anthropic.com/v1/models",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
        )
        if response.status_code >= 400:
            raise ProviderError(_extract_http_error(response, "Anthropic"))
        payload = response.json()
    return [
        {"id": item.get("id"), "label": item.get("display_name") or item.get("id"),
         "provider": "anthropic"}
        for item in payload.get("data", [])
    ]


async def _stream_anthropic(model: str, messages: list[dict], temperature: float,
                            stats: dict | None) -> AsyncIterator[str]:
    key = _key("ANTHROPIC_API_KEY")
    if not key:
        raise ProviderError("ANTHROPIC_API_KEY is not set")
    system_parts = [m["content"] for m in messages if m["role"] == "system"]
    convo = [
        {"role": m["role"], "content": m["content"]}
        for m in messages if m["role"] in ("user", "assistant")
    ]
    payload = {
        "model": model,
        "max_tokens": 1024,
        "temperature": temperature,
        "stream": True,
        "messages": convo,
    }
    if system_parts:
        payload["system"] = "\n".join(system_parts)
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        async with client.stream(
            "POST",
            "https://api.anthropic.com/v1/messages",
            json=payload,
            headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
        ) as response:
            if response.status_code >= 400:
                body = (await response.aread()).decode("utf-8", "ignore")
                raise ProviderError(f"Anthropic returned {response.status_code}: {body[:300]}")
            async for line in response.aiter_lines():
                line = line.strip()
                if not line or not line.startswith("data:"):
                    continue
                try:
                    event = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if event.get("type") == "content_block_delta":
                    text = (event.get("delta") or {}).get("text")
                    if text:
                        yield text
                elif event.get("type") == "message_delta" and stats is not None:
                    usage = event.get("usage") or {}
                    if usage.get("output_tokens"):
                        stats["tokens"] = usage["output_tokens"]
    if stats is not None:
        stats.setdefault("streaming", True)


# ── PRANAV-LLM (experimental, local) ────────────────────────────────────────

PRANAV_PRO_CHECKPOINT = config.PRANAV_DIR / "checkpoints" / "sft" / "pranav_pro_best.pt"
PRANAV_ULTRON_CHECKPOINT = config.PRANAV_DIR / "checkpoints" / "sft" / "pranav_ultron_best.pt"
PRANAV_SFT_CHECKPOINT = config.PRANAV_DIR / "checkpoints" / "sft" / "pranav_sft_best.pt"
PRANAV_BASE_CHECKPOINT = config.PRANAV_DIR / "checkpoints" / "pranav_best.pt"
PRANAV_CHECKPOINT = (
    PRANAV_PRO_CHECKPOINT if PRANAV_PRO_CHECKPOINT.is_file()
    else (
        PRANAV_ULTRON_CHECKPOINT if PRANAV_ULTRON_CHECKPOINT.is_file()
        else (PRANAV_SFT_CHECKPOINT if PRANAV_SFT_CHECKPOINT.is_file() else PRANAV_BASE_CHECKPOINT)
    )
)
PRANAV_TOKENIZER = config.PRANAV_DIR / "tokenizer" / "pranav_tokenizer.json"

_pranav_state: dict[str, Any] = {
    "status": "not_loaded",
    "error": None,
    "loaded_at": None,
    "load_seconds": None,
    "last_generation_seconds": None,
    "last_error": None,
    "generations": 0,
}
_pranav_adapter = None
_pranav_lock = asyncio.Lock()
_pranav_info_cache: dict[str, Any] | None = None


def _torch_available() -> tuple[bool, str | None]:
    try:
        import torch  # noqa: F401
        return True, None
    except Exception as exc:  # pragma: no cover - depends on host
        return False, str(exc)


def _current_pranav_checkpoint() -> Path:
    global PRANAV_CHECKPOINT
    if PRANAV_PRO_CHECKPOINT.is_file():
        PRANAV_CHECKPOINT = PRANAV_PRO_CHECKPOINT
    elif PRANAV_ULTRON_CHECKPOINT.is_file():
        PRANAV_CHECKPOINT = PRANAV_ULTRON_CHECKPOINT
    elif PRANAV_SFT_CHECKPOINT.is_file():
        PRANAV_CHECKPOINT = PRANAV_SFT_CHECKPOINT
    else:
        PRANAV_CHECKPOINT = PRANAV_BASE_CHECKPOINT
    return PRANAV_CHECKPOINT


def inspect_pranav_checkpoint(force: bool = False) -> dict[str, Any]:
    """Read real metadata from the checkpoint without loading the model."""
    global _pranav_info_cache
    ckpt = _current_pranav_checkpoint()
    if not force and _pranav_info_cache is not None and _pranav_info_cache.get("checkpoint_path") == str(ckpt):
        return _pranav_info_cache

    info: dict[str, Any] = {
        "provider": "pranav",
        "backend": "PyTorch (CPU)",
        "experimental": True,
        "pro_trained": PRANAV_PRO_CHECKPOINT.is_file(),
        "ultron_trained": PRANAV_ULTRON_CHECKPOINT.is_file(),
        "tier": (
            "pro" if ckpt == PRANAV_PRO_CHECKPOINT
            else ("ultron" if ckpt == PRANAV_ULTRON_CHECKPOINT else "base")
        ),
        "checkpoint_path": str(ckpt),
        "checkpoint_exists": ckpt.is_file(),
        "tokenizer_exists": PRANAV_TOKENIZER.is_file(),
        "checkpoint_bytes": ckpt.stat().st_size if ckpt.is_file() else None,
        "step": None,
        "vocab_size": None,
        "parameters": None,
        "layers": None,
        "embedding_dim": None,
        "heads": None,
        "error": None,
    }
    torch_ok, torch_error = _torch_available()
    info["torch_available"] = torch_ok
    if not torch_ok:
        info["error"] = f"PyTorch is not importable: {torch_error}"
        _pranav_info_cache = info
        return info
    if not info["checkpoint_exists"]:
        info["error"] = "Checkpoint file is missing"
        _pranav_info_cache = info
        return info
    try:
        import torch

        payload = torch.load(ckpt, map_location="cpu", weights_only=False)
        info["step"] = payload.get("step")
        info["vocab_size"] = payload.get("vocab_size")
        model_config = payload.get("model_config") or {}
        info["layers"] = (model_config.get("num_layers") or model_config.get("n_layers")
                          or model_config.get("n_layer"))
        info["embedding_dim"] = model_config.get("d_model") or model_config.get("embed_dim")
        info["heads"] = (model_config.get("num_heads") or model_config.get("n_heads")
                         or model_config.get("n_head"))
        info["context_length"] = model_config.get("context_length")
        state = payload.get("model_state_dict") or {}
        info["parameters"] = int(sum(t.numel() for t in state.values() if hasattr(t, "numel")))
        info["model_config"] = model_config
    except Exception as exc:
        info["error"] = f"Could not read checkpoint: {exc}"
    _pranav_info_cache = info
    return info


def pranav_status(force: bool = False) -> dict[str, Any]:
    info = inspect_pranav_checkpoint(force=force)
    return {
        "provider": "pranav",
        "label": PROVIDER_LABELS["pranav"],
        "experimental": True,
        "available": bool(info.get("checkpoint_exists") and info.get("torch_available")
                          and not info.get("error")),
        "load_status": _pranav_state["status"],
        "load_error": _pranav_state["error"],
        "last_error": _pranav_state["last_error"],
        "loaded_at": _pranav_state["loaded_at"],
        "load_seconds": _pranav_state["load_seconds"],
        "last_generation_seconds": _pranav_state["last_generation_seconds"],
        "generations": _pranav_state["generations"],
        "details": info,
        "cag_mag": (
            _pranav_adapter.cag_mag_stats()
            if _pranav_adapter is not None and hasattr(_pranav_adapter, "cag_mag_stats")
            else {"mode": "CAG+MAG (pending model load)"}
        ),
        "note": (
            "PRANAV-LLM Pro is active (8 layers, 384 dim, 512 context + CAG/MAG grounding)."
            if info.get("pro_trained")
            else (
                "PRANAV-LLM is running the ULTRON fine-tuned checkpoint."
                if info.get("ultron_trained")
                else "PRANAV-LLM is using the small sample checkpoint (run PRANAV-LLM/train-pro.bat to upgrade to PRANAV-LLM Pro)."
            )
        ),
    }


def _load_pranav_sync(force: bool = False) -> Any:
    """Import and construct the existing adapter (blocking). Runs in a thread."""
    start = time.perf_counter()
    base = str(config.BASE_DIR)
    if base not in sys.path:
        sys.path.insert(0, base)
    from core.pranav_adapter import get_pranav  # type: ignore

    adapter = get_pranav(force_reload=force)
    _pranav_state["load_seconds"] = round(time.perf_counter() - start, 2)
    return adapter


async def load_pranav(force: bool = False) -> dict[str, Any]:
    """Actually load the PRANAV model. Reports the real outcome."""
    global _pranav_adapter, _pranav_info_cache
    async with _pranav_lock:
        if not force and _pranav_state["status"] == "loaded" and _pranav_adapter is not None:
            latest = _current_pranav_checkpoint()
            if getattr(_pranav_adapter, "checkpoint_path", None) == latest:
                return pranav_status()
        _pranav_info_cache = None
        _pranav_state.update(status="loading", error=None)
        try:
            _pranav_adapter = await asyncio.to_thread(_load_pranav_sync, force)
            _pranav_state.update(
                status="loaded",
                error=None,
                loaded_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
            )
        except Exception as exc:
            _pranav_adapter = None
            _pranav_state.update(status="error", error=f"{type(exc).__name__}: {exc}")
    return pranav_status(force=True)


async def _generate_pranav(
    messages: list[dict], stats: dict | None, temperature: float = 0.4
) -> str:
    global _pranav_adapter
    if _pranav_adapter is None:
        await load_pranav()
    if _pranav_adapter is None:
        raise ProviderError(_pranav_state.get("error") or "PRANAV model is not loaded")

    user_parts = [m["content"] for m in messages if m["role"] == "user"]
    prompt = user_parts[-1].strip() if user_parts else ""
    if not prompt:
        raise ProviderError("Prompt is empty.")

    start = time.perf_counter()
    try:
        memories = []
        try:
            from . import db as _db
            memories = _db.list_memories()
        except Exception:
            memories = []

        # Pass persistent MAG memories and recent conversation history alongside prompt.
        text = await asyncio.to_thread(
            _pranav_adapter.generate,
            prompt,
            "",
            memories=memories,
            history=messages,
        )
    except Exception as exc:
        _pranav_state["last_error"] = str(exc)
        raise ProviderError(f"PRANAV generation failed: {exc}") from exc
    elapsed = round(time.perf_counter() - start, 2)
    _pranav_state["last_generation_seconds"] = elapsed
    _pranav_state["generations"] += 1
    if stats is not None:
        stats["streaming"] = False
        stats["generation_seconds"] = elapsed
        stats["note"] = "PRANAV returns complete text; there is no token streaming."
    return text


# ── public API ──────────────────────────────────────────────────────────────

async def list_models(provider: str, force: bool = False) -> list[dict]:
    cached = _list_cache.get(provider)
    now = time.monotonic()
    if cached and not force and now - cached[0] < CACHE_TTL:
        return cached[1]

    if provider == "ollama":
        models = await _ollama_tags()
    elif provider in OPENAI_COMPATIBLE:
        models = await _openai_models(provider)
    elif provider == "gemini":
        models = await _gemini_models()
    elif provider == "anthropic":
        models = await _anthropic_models()
    elif provider == "pranav":
        models = [
            {
                "id": (
                    "pranav_pro" if PRANAV_PRO_CHECKPOINT.is_file()
                    else ("pranav_ultron" if PRANAV_ULTRON_CHECKPOINT.is_file() else "pranav_best")
                ),
                "label": f"PRANAV-LLM ({_current_pranav_checkpoint().name})",
                "provider": "pranav",
                "experimental": True,
            }
        ]
    else:
        raise ProviderError(f"Unknown provider: {provider}")

    _list_cache[provider] = (now, models)
    return models


def provider_configured(provider: str) -> bool:
    if provider in ("ollama", "pranav"):
        return True
    if provider in OPENAI_COMPATIBLE:
        return bool(_key(OPENAI_COMPATIBLE[provider]["key_env"]))
    if provider == "gemini":
        return bool(_key("GEMINI_API_KEY") or _key("GOOGLE_API_KEY"))
    if provider == "anthropic":
        return bool(_key("ANTHROPIC_API_KEY"))
    return False


async def provider_status(provider: str) -> dict:
    """Real status: whether it is configured and whether it answers right now."""
    label = PROVIDER_LABELS.get(provider, provider)
    base = {
        "provider": provider,
        "label": label,
        "configured": provider_configured(provider),
        "models": [],
        "status": "unavailable",
        "detail": None,
        "latency_ms": None,
    }
    if provider == "pranav":
        status = pranav_status()
        base.update(
            status="available" if status["available"] else "unavailable",
            detail=status["note"] if status["available"] else status["details"].get("error"),
            models=[{
                "id": (
                    "pranav_pro" if PRANAV_PRO_CHECKPOINT.is_file()
                    else ("pranav_ultron" if PRANAV_ULTRON_CHECKPOINT.is_file() else "pranav_best")
                ),
                "label": _current_pranav_checkpoint().name,
                "provider": "pranav",
            }],
        )
        base["experimental"] = True
        base["load_status"] = status["load_status"]
        return base

    if not base["configured"]:
        key_env = (
            OPENAI_COMPATIBLE[provider]["key_env"]
            if provider in OPENAI_COMPATIBLE
            else "GEMINI_API_KEY" if provider == "gemini"
            else "ANTHROPIC_API_KEY" if provider == "anthropic"
            else None
        )
        base["detail"] = f"{key_env} is not set" if key_env else "Not configured"
        return base

    started = time.perf_counter()
    try:
        models = await list_models(provider, force=True)
        base.update(
            status="available",
            models=models,
            latency_ms=round((time.perf_counter() - started) * 1000),
            detail=f"{len(models)} model(s) reported by the backend",
        )
    except Exception as exc:
        base.update(status="error", detail=str(exc))
    return base


ALL_PROVIDERS = ["ollama", "pranav", "groq", "gemini", "openai", "openrouter", "anthropic"]


async def describe_all(status_full: bool = False) -> list[dict]:
    if status_full:
        return await asyncio.gather(*(provider_status(p) for p in ALL_PROVIDERS))
    results = []
    for provider in ALL_PROVIDERS:
        results.append(
            {
                "provider": provider,
                "label": PROVIDER_LABELS.get(provider, provider),
                "configured": provider_configured(provider),
            }
        )
    return results


async def stream_chat(
    provider: str,
    model: str,
    messages: list[dict],
    temperature: float = 0.7,
    stats: dict | None = None,
) -> AsyncIterator[str]:
    if stats is None:
        stats = {}
    if provider == "ollama":
        async for chunk in _stream_ollama(model, messages, temperature, stats):
            yield chunk
    elif provider in OPENAI_COMPATIBLE:
        async for chunk in _stream_openai(provider, model, messages, temperature, stats):
            yield chunk
    elif provider == "gemini":
        async for chunk in _stream_gemini(model, messages, temperature, stats):
            yield chunk
    elif provider == "anthropic":
        async for chunk in _stream_anthropic(model, messages, temperature, stats):
            yield chunk
    elif provider == "pranav":
        text = await _generate_pranav(messages, stats, temperature)
        if text:
            yield text
    else:
        raise ProviderError(f"Unknown provider: {provider}")


async def complete(
    provider: str,
    model: str,
    messages: list[dict],
    temperature: float = 0.7,
    max_chars: int | None = None,
) -> dict:
    """Collect a full response. Used for summarisation and document QA."""
    stats: dict[str, Any] = {}
    parts: list[str] = []
    started = time.perf_counter()
    async for chunk in stream_chat(provider, model, messages, temperature, stats):
        parts.append(chunk)
    text = "".join(parts).strip()
    if max_chars and len(text) > max_chars:
        text = text[:max_chars].rstrip() + "\u2026"
    return {
        "text": text,
        "provider": provider,
        "model": model,
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "tokens": stats.get("tokens"),
        "streaming": stats.get("streaming", False),
    }
