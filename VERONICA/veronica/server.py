"""Unified VERONICA server: API + static web application.

Run from `PRANORA/VERONICA`:

    python -m veronica.server

Desktop (Electron) and web both use the same backend and the same UI files.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from . import __version__, automation, config, db, metrics, providers, wake_service
from . import routes


def _configure_logging() -> None:
    config.ensure_directories()
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        handlers.append(logging.FileHandler(config.LOG_FILE, encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
    # Request URLs can carry query parameters; keep third-party libraries quiet.
    for noisy in ("httpx", "httpcore", "faster_whisper", "comtypes"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    _configure_logging()
    logger = logging.getLogger("veronica")
    config.ensure_directories()
    db.init_db()
    report = db.migrate_legacy_data()
    metrics.start()
    automation.start()
    try:
        wake_service.get_wake_service().start(asyncio.get_running_loop())
    except Exception as exc:
        logger.warning("Wake-word service could not start: %s", exc)
    await _bootstrap_active_model(logger)
    logger.info("VERONICA %s starting on http://%s:%s", __version__, config.HOST, config.PORT)
    if report["facts_imported"] or report["reminders_imported"]:
        logger.info(
            "Legacy import: %s memories, %s reminders",
            report["facts_imported"], report["reminders_imported"],
        )
    try:
        yield
    finally:
        wake_service.get_wake_service().stop()
        await automation.stop()
        await metrics.stop()
        logger.info("VERONICA server stopped")


async def _bootstrap_active_model(logger: logging.Logger) -> None:
    """On a fresh install, point the app at a provider that actually answers.

    Runs once. If the user has already chosen a model, nothing is changed.
    """
    if db.meta_get("initial_model_selected") == "1":
        return
    if db.query_one("SELECT key FROM settings WHERE key = 'active_model'"):
        db.meta_set("initial_model_selected", "1")
        return

    preference = {
        "ollama": ("llama3.2", "llama3.1", "llama3", "phi3:mini"),
        "groq": ("llama-3.1-8b-instant",),
        "gemini": ("gemini-flash-latest", "gemini-2.5-flash"),
        "openrouter": (),
        "openai": ("gpt-4o-mini",),
        "anthropic": (),
    }
    for provider in ("ollama", "groq", "gemini", "openrouter", "openai", "anthropic"):
        try:
            status = await providers.provider_status(provider)
        except Exception:
            continue
        models = status.get("models") or []
        if status.get("status") != "available" or not models:
            continue
        ids = [m["id"] for m in models]
        chosen = next((m for m in preference.get(provider, ()) if m in ids), ids[0])
        db.set_setting("active_provider", provider)
        db.set_setting("active_model", chosen)
        logger.info("Initial model selected: %s / %s", provider, chosen)
        break
    db.meta_set("initial_model_selected", "1")


def create_app() -> FastAPI:
    app = FastAPI(
        title="VERONICA",
        description="PRANORA personal AI assistant backend",
        version=__version__,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            "X-Speech-Chars",
            "X-Voice-Profile",
            "X-TTS-Provider",
            "X-TTS-Fallback-Used",
            "Content-Disposition",
        ],
    )

    @app.middleware("http")
    async def no_cache_ui_assets(request, call_next):
        response = await call_next(request)
        if not request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store, must-revalidate"
        return response

    app.include_router(routes.router)

    # Compatibility with the legacy endpoints used by older tools.
    @app.get("/health")
    async def legacy_health():
        provider, model = routes._active()
        return {"status": "online", "model": model, "provider": provider,
                "agent": "VERONICA", "version": __version__}

    @app.get("/nn-stats")
    async def legacy_nn_stats():
        current = metrics.latest()
        return {
            "total_cpu": current.get("cpu_percent"),
            "total_ram": current.get("ram_percent"),
            "total_disk": current.get("disk_percent"),
        }

    # The unified web application (same files Electron loads).
    if config.UI_DIR.is_dir():
        app.mount("/", StaticFiles(directory=str(config.UI_DIR), html=True), name="ui")

    return app


app = create_app()


def main() -> None:
    uvicorn.run(
        "veronica.server:app",
        host=config.HOST,
        port=config.PORT,
        log_level="info",
        reload=False,
    )


if __name__ == "__main__":
    main()
