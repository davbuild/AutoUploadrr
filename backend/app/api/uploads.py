"""Putting a video file on the server from the browser, to make a job from it.

The body of the request IS the file (no multipart), so it streams to disk in chunks and never sits in memory, and
the browser can report progress. It lands in ``<upload folder>/uploads``, inside the folders jobs may read from, under a
name that cannot leave that folder.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app import audit
from app.api.deps import session_user
from app.api.limits import limited
from app.config import get_settings
from app.diskspace import GIB, disk_usage
from app.guards import InvalidSource, validate_media_path
from app.orm import User
from app.settings_store import load_settings
from app.uploadfiles import FOLDER, clean_name, free_name

router = APIRouter(prefix="/api/uploads", tags=["uploads"])

def _limits() -> tuple[int, int]:
    """(biggest file allowed in bytes, bytes that can be written while keeping the configured free-space minimum)."""
    settings, cfg = get_settings(), load_settings()
    cap = int(settings.max_upload_gb * GIB) if settings.max_upload_gb > 0 else 1 << 62
    room = disk_usage(settings.upload_root).free - int(cfg.min_free_gb * GIB)
    return cap, max(room, 0)


@router.put("")
async def upload_file(request: Request, name: str = Query(min_length=1, max_length=400), user: User = Depends(session_user),
                      _rate: None = Depends(limited("upload", 1000, 60))) -> dict:
    settings = get_settings()
    try:
        safe = clean_name(name)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    folder = settings.upload_root / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    try:
        folder = validate_media_path(str(folder), settings.allowed_roots)
    except InvalidSource as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "La carpeta de subidas no está dentro de las carpetas de medios permitidas") from exc

    cap, room = _limits()
    declared = request.headers.get("content-length")
    if declared and declared.isdigit():
        if int(declared) > cap:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"El archivo supera el máximo de {settings.max_upload_gb:g} GB")
        if int(declared) > room:
            raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, "No hay espacio libre suficiente para este archivo")

    target = free_name(folder, safe)
    partial = target.with_name(target.name + ".part")
    written = 0
    try:
        with partial.open("wb") as fh:
            async for chunk in request.stream():
                written += len(chunk)
                if written > cap:
                    raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"El archivo supera el máximo de {settings.max_upload_gb:g} GB")
                if written > room:
                    raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, "Se acabó el espacio libre durante la subida")
                await asyncio.to_thread(fh.write, chunk)
        if written == 0:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "El archivo está vacío")
        partial.replace(target)
    except BaseException:                                  # includes the client hanging up halfway
        partial.unlink(missing_ok=True)
        raise
    audit.record("file.upload", request=request, target=target.name, detail=f"{written} bytes")
    return {"path": str(target), "name": target.name, "size": written}
