from __future__ import annotations

import os
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel

from app import arr_jobs, audit
from app.api.deps import admin_user, session_user
from app.api.jobs import owned_job
from app.api.limits import limited
from app.arr import ArrClient, ArrConfig, ArrError
from app.orm import User
from app.pathmaps import translate
from app.settings_store import load_settings

router = APIRouter(prefix="/api/arr", tags=["arr"])


@router.get("/status")
def configured(_: User = Depends(session_user)) -> dict:
    """Which of the two programs can receive titles, so the search page shows the right buttons."""
    s = load_settings()
    return {"radarr": bool(s.radarr and s.radarr.ready), "sonarr": bool(s.sonarr and s.sonarr.ready)}


@router.get("/series/search")
async def search_series(q: str = Query(min_length=2, max_length=120), _: User = Depends(session_user),
                        _rate: None = Depends(limited("arr-series-search", 30, 60))) -> list[dict]:
    """Find a series by title through Sonarr's lookup (TheTVDB), for when TMDb has no match. Each hit carries its TVDB id and, when
    Sonarr knows it, the TMDb one."""
    config = load_settings().sonarr
    if config is None or not config.ready:
        raise HTTPException(status.HTTP_409_CONFLICT, "Sonarr no está configurado en Ajustes")
    client = ArrClient("sonarr", config)
    try:
        return await client.search_series(q.strip())
    except ArrError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()


class TestBody(BaseModel):
    url: str | None = None
    api_key: str | None = None          # empty = the stored one


@router.post("/{kind}/test")
async def test_connection(kind: Literal["radarr", "sonarr"], body: TestBody, _: User = Depends(admin_user),
                          _rate: None = Depends(limited("arr-test", 30, 60))) -> dict:
    """Try an address and key (typed in the form, or the stored ones) and list the program's quality profiles."""
    stored = getattr(load_settings(), kind)
    try:
        config = ArrConfig(url=body.url or (stored.url if stored else ""), api_key=(body.api_key or "").strip() or (stored.api_key if stored else ""))
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Escribe la dirección completa, p. ej. http://192.168.1.10:7878") from exc
    if not config.api_key:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Falta la clave de API")
    client = ArrClient(kind, config)
    try:
        folders = await client.library_folders()
        maps = load_settings().hook_path_maps
        return {**await client.status(), "profiles": await client.profiles(), "root_folders": folders,
                # whether AutoUploadrr sees each library folder at the path the program reports (after the path translation)
                "folders_visible": {f: os.path.isdir(translate(f, maps)) for f in folders},
                "naming_enabled": await client.naming_enabled()}
    except ArrError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()


@router.post("/job/{job_id}")
async def add_job_title(job_id: int, request: Request, user: User = Depends(session_user), _rate: None = Depends(limited("arr-add", 30, 60))) -> dict:
    """Tell Radarr or Sonarr about the title of a job whose files AutoUploadrr has prepared. It searches and fetches nothing."""
    owned_job(job_id, user)
    try:
        result = await arr_jobs.add_job(job_id)
    except ArrError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT if "configurado" in str(exc) else status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    audit.record("arr.add", request=request, target=f"#{job_id}", detail=f"{result['program']}: {result['status']}")
    return result
