from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from app import audit, romm_jobs
from app.api.deps import admin_user, session_user
from app.api.jobs import owned_job
from app.api.limits import limited
from app.orm import User
from app.romm import RommClient, RommConfig, RommError
from app.settings_store import load_settings

router = APIRouter(prefix="/api/romm", tags=["romm"])


@router.get("/status")
def configured(_: User = Depends(session_user)) -> dict:
    """Whether RomM can be read, so the trackers page shows the games tab."""
    s = load_settings()
    return {"romm": bool(s.romm and s.romm.ready)}


class TestBody(BaseModel):
    url: str | None = None
    token: str | None = None             # empty = the stored one
    library_path: str | None = None


@router.post("/test")
async def test_connection(body: TestBody, _: User = Depends(admin_user), _rate: None = Depends(limited("romm-test", 30, 60))) -> dict:
    """Try an address and token (typed in the form, or the stored ones) and count what RomM holds."""
    stored = load_settings().romm
    try:
        config = RommConfig(url=body.url or (stored.url if stored else ""), token=(body.token or "").strip() or (stored.token if stored else ""))
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Escribe la dirección completa, p. ej. http://192.168.1.10:8080") from exc
    if not config.token:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Falta el token de cliente")
    client = RommClient(config)
    try:
        found = await client.status()
    except RommError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()
    library = (body.library_path if body.library_path is not None else (stored.library_path if stored else "")).strip()
    return {**found, "library_visible": bool(library) and os.path.isdir(os.path.join(library, "roms"))}


@router.post("/job/{job_id}")
async def add_job_game(job_id: int, request: Request, user: User = Depends(session_user), _rate: None = Depends(limited("romm-add", 30, 60))) -> dict:
    """Put the game of a job into RomM's library and ask it to scan. The file is linked there; the original stays and keeps seeding."""
    owned_job(job_id, user)
    try:
        result = await romm_jobs.add_job(job_id)
    except RommError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    audit.record("romm.add", request=request, target=f"#{job_id}", detail=result["status"])
    return result
