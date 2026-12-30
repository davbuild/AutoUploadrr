from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import current_user
from app.api.limits import limited
from app.orm import User
from app.settings_store import load_settings
from app.uploader.games import PLATFORMS
from app.uploader.igdb import IgdbClient, IgdbError, image_url

router = APIRouter(prefix="/api/igdb", tags=["igdb"])


@router.get("/search")
async def search_games(
    q: str = Query(min_length=2, max_length=120),
    platform: str | None = Query(default=None, max_length=12),
    _: User = Depends(current_user),
    _rate: None = Depends(limited("igdb-search", 60, 60)),
) -> list[dict]:
    """Find a game on IGDB by name. Used in the review step when the automatic match is wrong or missing."""
    cfg = load_settings()
    if not (cfg.igdb_client_id and cfg.igdb_client_secret):
        raise HTTPException(status.HTTP_409_CONFLICT, "Configura primero las credenciales de IGDB en Ajustes")
    client = IgdbClient(cfg.igdb_client_id, cfg.igdb_client_secret)
    try:
        found = await client.search(q.strip(), PLATFORMS.get(platform or "", ("", ()))[1])
        if not found and platform:
            found = await client.search(q.strip())          # nothing on that platform: look everywhere
    except IgdbError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()
    out = []
    for g in found:
        released = g.get("first_release_date")
        cover = (g.get("cover") or {}).get("image_id")
        out.append({
            "id": g["id"], "title": g.get("name", ""), "year": time.gmtime(released).tm_year if released else None,
            "overview": (g.get("summary") or "")[:300], "poster_url": image_url(cover, "t_cover_small") if cover else None,
            "platforms": [p["name"] for p in g.get("platforms") or [] if p.get("name")][:6],
        })
    return out
