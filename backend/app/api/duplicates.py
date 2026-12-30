from __future__ import annotations

import asyncio
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator

from app.api.deps import session_user
from app.api.limits import limited
from app.orm import User
from app.settings_store import load_settings
from app.uploader.retry import reason
from app.uploader.trackers.unit3d import Unit3dTracker

router = APIRouter(prefix="/api/duplicates", tags=["duplicates"])

MAX_SHOWN = 30


class Lookup(BaseModel):
    tmdb_id: int | None = Field(default=None, gt=0, le=999_999_999)
    igdb_id: int | None = Field(default=None, gt=0, le=999_999_999)      # a game, looked up by its IGDB id
    kind: Literal["movie", "tv", "game"] = "movie"
    season: int | None = Field(default=None, ge=0, le=200)
    trackers: list[str] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def _one_id(self) -> Lookup:
        if (self.igdb_id if self.kind == "game" else self.tmdb_id) is None:
            raise ValueError("falta el id del título")
        return self


async def _one(name: str, body: Lookup) -> dict:
    cfg = load_settings().effective_tracker(name)
    if cfg is None:
        return {"tracker": name, "items": [], "total": 0, "error": "No existe ese tracker"}
    tracker = Unit3dTracker(cfg)
    try:
        if body.kind == "game":
            items = await tracker.lookup_game(body.igdb_id or 0)
        else:
            items = await tracker.lookup(body.tmdb_id or 0, body.season if body.kind == "tv" else None)
        return {"tracker": name, "items": items[:MAX_SHOWN], "total": len(items), "error": None}
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        text = "La API key fue rechazada" if code in (401, 403) else f"El tracker respondió HTTP {code}"
        return {"tracker": name, "items": [], "total": 0, "error": text}
    except httpx.HTTPError as exc:
        return {"tracker": name, "items": [], "total": 0, "error": f"El tracker no responde ({reason(exc)})"}
    finally:
        await tracker.aclose()


@router.post("/lookup")
async def lookup(body: Lookup, _: User = Depends(session_user), _rate: None = Depends(limited("lookup", 30, 60))) -> list[dict]:
    """Which of the chosen trackers already have a title, before anything is prepared. Read-only: it only asks each tracker."""
    unknown = [n for n in body.trackers if load_settings().tracker(n) is None]
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Trackers desconocidos: {', '.join(unknown)}")
    return list(await asyncio.gather(*(_one(name, body) for name in dict.fromkeys(body.trackers))))
