from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import StringConstraints

from app import news_have
from app.api.deps import current_user
from app.api.limits import limited
from app.orm import Role, User
from app.uploader.justwatch import JustWatchClient, JustWatchError

router = APIRouter(prefix="/api/justwatch", tags=["justwatch"])

Country = Annotated[str, StringConstraints(pattern=r"^[A-Za-z]{2}$")]


@router.get("/packages")
async def packages(country: Country, _: User = Depends(current_user), _rate: None = Depends(limited("jw-packages", 60, 60))) -> list[dict]:
    """The streaming platforms of a country (the same ids as TMDb's), for the filter of the new-titles page and the alerts."""
    client = JustWatchClient()
    try:
        return await client.packages(country)
    except JustWatchError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()


@router.get("/new")
async def new_titles(
    country: Country = "ES",
    platform: str | None = Query(default=None, pattern=r"^[a-z0-9]{2,8}(,[a-z0-9]{2,8}){0,19}$", description="Códigos cortos de plataforma separados por comas; sin ellos, las principales del país"),
    kind: Literal["any", "movie", "tv"] = "any",
    days: int = Query(default=3, ge=1, le=7),
    monetization: Literal["flatrate", "free", "ads", "rent", "buy"] | None = None,
    user: User = Depends(current_user),
    _rate: None = Depends(limited("jw-new", 30, 60)),
) -> list[dict]:
    """What the platforms added in the last days, per day and platform (as justwatch.com/es/peliculas/nuevo). Each title says in `have`
    whether it is already uploaded, in the Radarr/Sonarr library or has a job ("uploaded" | "library" | "job" | null)."""
    client = JustWatchClient()
    try:
        feed = await client.feed(country, platform.split(",") if platform else [], days=days, kind=kind, monetization=monetization)
        owner = None if user.role == Role.ADMIN.value else user.id
        return news_have.mark(feed, await news_have.build_index(owner))
    except JustWatchError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()
