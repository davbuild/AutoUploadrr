from __future__ import annotations

from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, status

from app import tracker_library
from app.api.deps import session_user
from app.api.limits import limited
from app.arr import ArrError
from app.orm import Role, User
from app.romm import RommError
from app.settings_store import load_settings
from app.uploader.retry import reason
from app.uploader.trackers.unit3d import Unit3dTracker

router = APIRouter(prefix="/api/tracker-library", tags=["tracker-library"])


def _owner(user: User) -> int | None:
    return None if user.role == Role.ADMIN.value else user.id


def _known(name: str) -> None:
    if load_settings().tracker(name) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe ese tracker")


@router.get("")
def overview(user: User = Depends(session_user)) -> list[dict]:
    """Each configured tracker with how many uploads AutoUploadrr has made to it."""
    done = tracker_library.counts(_owner(user))
    return [{"name": t.name, "uploads": done.get(t.name, 0), "games": t.accepts_games()} for t in load_settings().trackers]


@router.get("/{name}/uploads")
def uploads(name: str, user: User = Depends(session_user)) -> list[dict]:
    _known(name)
    return tracker_library.uploads_of(name, _owner(user))


@router.get("/{name}/library")
async def library(name: str, source: Literal["radarr", "sonarr", "romm"], user: User = Depends(session_user),
                  _rate: None = Depends(limited("tracker-library", 30, 60))) -> list[dict]:
    """The Radarr movies or Sonarr seasons that have files, marked with the upload to this tracker. What the tracker itself has is asked
    apart (/api/duplicates/lookup), one title at a time."""
    _known(name)
    s = load_settings()
    config = getattr(s, source)
    if config is None or not config.ready:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{'RomM' if source == 'romm' else source.capitalize()} no está configurado en Ajustes")
    try:
        if source == "romm":
            return await tracker_library.romm_library(name, config, _owner(user))
        return await tracker_library.library(name, source, config, s.hook_path_maps, _owner(user))
    except (ArrError, RommError) as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc


@router.get("/{name}/mine")
async def mine(name: str, _: User = Depends(session_user), _rate: None = Depends(limited("tracker-mine", 30, 60))) -> dict:
    """What the configured account has on the tracker, whoever uploaded it (this app or by hand). Asked to the tracker itself."""
    cfg = load_settings().effective_tracker(name)
    if cfg is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe ese tracker")
    if not cfg.username.strip():
        return {"configured": False, "items": [], "error": None}
    return await _ask(cfg, lambda tracker: tracker.my_uploads(), configured=True)


@router.get("/{name}/requests")
async def requests(name: str, _: User = Depends(session_user), _rate: None = Depends(limited("tracker-requests", 30, 60))) -> dict:
    """The requests still open on the tracker. Asked to the tracker itself."""
    cfg = load_settings().effective_tracker(name)
    if cfg is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe ese tracker")
    return await _ask(cfg, lambda tracker: tracker.open_requests(), configured=True)


async def _ask(cfg, fetch, *, configured: bool) -> dict:
    tracker = Unit3dTracker(cfg)
    try:
        return {"configured": configured, "items": await fetch(tracker), "error": None}
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        return {"configured": True, "items": [], "error": "La API key fue rechazada" if code in (401, 403) else f"El tracker respondió HTTP {code}"}
    except httpx.HTTPError as exc:
        return {"configured": True, "items": [], "error": f"El tracker no responde ({reason(exc)})"}
    except (ValueError, TypeError, AttributeError):
        return {"configured": True, "items": [], "error": "El tracker respondió algo que no se entiende"}
    finally:
        await tracker.aclose()
