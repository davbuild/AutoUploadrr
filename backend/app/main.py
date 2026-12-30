from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from app import apidocs, errors, keyrotation, observability, restore, session
from app.api import arr as arr_api
from app.api import audit as audit_api
from app.api import auth, jobs, review
from app.api import duplicates as duplicates_api
from app.api import igdb as igdb_api
from app.api import justwatch as justwatch_api
from app.api import push as push_api
from app.api import queue as queue_api
from app.api import romm as romm_api
from app.api import sessions as sessions_api
from app.api import settings as settings_api
from app.api import system as system_api
from app.api import tmdb as tmdb_api
from app.api import tokens as tokens_api
from app.api import trackerlib as trackerlib_api
from app.api import uploads as uploads_api
from app.config import Settings, get_settings
from app.db import init_db, session_scope
from app.orm import Role, User
from app.presets import seed_defaults
from app.ratelimit import RateLimiter
from app.runner import JobRunner
from app.security import hash_password
from app.telegram_bot import TelegramBot

log = logging.getLogger(__name__)
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def bootstrap_admin(settings: Settings) -> None:
    """Create the first admin from env vars, only while no users exist."""
    if not (settings.bootstrap_admin_email and settings.bootstrap_admin_password):
        return
    with session_scope() as db:
        if db.scalar(select(func.count()).select_from(User)):
            return
        db.add(
            User(
                email=settings.bootstrap_admin_email.lower(),
                password_hash=hash_password(settings.bootstrap_admin_password),
                role=Role.ADMIN.value,
            )
        )
    log.info("Created bootstrap admin %s", settings.bootstrap_admin_email)


def quiet_http_logs() -> None:
    """httpx logs every request URL at INFO, and several APIs we call carry their secret in the URL
    (Telegram's bot token, imgbb and TMDb keys). Only warnings and errors may reach the logs."""
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    quiet_http_logs()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        observability.install_logging()
        keyrotation.recover_pending(settings.data_dir)  # finish or undo a key rotation that was cut short
        restore.apply_pending(settings.data_dir)       # a restore staged from the panel takes effect before the database opens
        init_db(settings)
        bootstrap_admin(settings)
        if settings.seed_defaults:
            seed_defaults()   # only while nothing has been saved, with or without users
        app.state.runner = JobRunner(settings)
        await app.state.runner.start()
        app.state.bot = TelegramBot(app)
        await app.state.bot.start()
        yield
        await app.state.bot.stop()
        await app.state.runner.stop()

    app = FastAPI(title="AutoUploadrr", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)   # see apidocs.py
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type"],
    )
    errors.install(app)
    app.state.limiter = RateLimiter()
    app.state.request_stats = observability.RequestStats()
    app.add_middleware(observability.MetricsMiddleware)
    app.add_middleware(session.RateLimitMiddleware)
    app.add_middleware(session.SecurityHeadersMiddleware)
    app.include_router(auth.router)
    app.include_router(jobs.router)
    app.include_router(review.router)
    app.include_router(push_api.router)
    app.include_router(arr_api.router)
    app.include_router(romm_api.router)
    app.include_router(settings_api.router)
    app.include_router(tmdb_api.router)
    app.include_router(igdb_api.router)
    app.include_router(justwatch_api.router)
    app.include_router(tokens_api.router)
    app.include_router(queue_api.router)
    app.include_router(audit_api.router)
    app.include_router(uploads_api.router)
    app.include_router(duplicates_api.router)
    app.include_router(trackerlib_api.router)
    app.include_router(sessions_api.router)
    app.include_router(system_api.router)
    apidocs.install(app)
    if FRONTEND_DIST.is_dir():
        mount_frontend(app, FRONTEND_DIST)
    return app


def mount_frontend(app: FastAPI, dist: Path) -> None:
    """Serve the built panel; unknown non-API paths get index.html so client routes survive a reload."""
    root = dist.resolve()
    index = root / "index.html"
    if (root / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404, detail="No encontrado")
        candidate = (root / path).resolve()
        if path and candidate.is_file() and root in candidate.parents:
            kind = "application/manifest+json" if candidate.suffix == ".webmanifest" else None
            return FileResponse(candidate, media_type=kind, headers={"Cache-Control": "no-cache"} if candidate.name == "sw.js" else None)
        return FileResponse(index)


app = create_app()
