from __future__ import annotations

import asyncio
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, StringConstraints

from app.api.deps import current_user
from app.api.limits import limited
from app.orm import User
from app.settings_store import load_settings
from app.uploader.models import MediaKind
from app.uploader.tmdb import TmdbClient, TmdbError, TmdbNotFound

router = APIRouter(prefix="/api/tmdb", tags=["tmdb"])

Country = Annotated[str, StringConstraints(pattern=r"^[A-Za-z]{2}$")]


_PROVIDERS = r"^\d{1,6}(,\d{1,6}){0,19}$"          # platform ids, comma separated: ?provider_id=8,119


def _ids(provider_id: str | None) -> list[int] | None:
    return [int(i) for i in provider_id.split(",")] if provider_id else None


async def _with_platforms(client: TmdbClient, found: list[dict], country: str | None, only_available: bool, limit: int, provider_ids: list[int] | None = None) -> list[dict]:
    """With a country every title says which platforms carry it there; `only_available` also drops the ones no platform carries and
    `provider_ids` keeps only the ones one of those platforms carries."""
    if not country:
        return found[:limit]
    return await client.with_platforms(found, country.upper(), only_available=only_available, limit=limit, provider_ids=provider_ids)


def _pool(country: str | None, only_available: bool, provider_ids: list[int] | None, wanted: int) -> int:
    """How many candidates to fetch: filtering throws some away, so look at more than will be shown."""
    return 40 if country and provider_ids else 20 if country and only_available else wanted


@router.get("/search")
async def search_titles(
    q: str = Query(min_length=2, max_length=120),
    kind: Literal["movie", "tv", "any"] = "any",
    year: int | None = Query(default=None, ge=1870, le=2100),
    country: Country | None = None,
    only_available: bool = False,
    provider_id: str | None = Query(default=None, pattern=_PROVIDERS),
    _: User = Depends(current_user),
    _rate: None = Depends(limited("tmdb-search", 60, 60)),
) -> list[dict]:
    """Find a title on TMDb by name. Used in the review step when the automatic match is wrong or missing."""
    api_key = load_settings().tmdb_api_key
    if not api_key:
        raise HTTPException(status.HTTP_409_CONFLICT, "Configura primero la clave de TMDb en Ajustes")
    client = TmdbClient(api_key)
    try:
        wanted = 10
        found = await client.search(q.strip(), None if kind == "any" else MediaKind(kind), year, limit=_pool(country, only_available, _ids(provider_id), wanted))
        return await _with_platforms(client, found, country, only_available, wanted, _ids(provider_id))
    except TmdbError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()


@router.get("/watch")
async def where_to_watch(
    id: int = Query(ge=1, le=999_999_999),
    kind: Literal["movie", "tv"] = "movie",
    country: Country = "ES",
    title: str = Query(default="", max_length=200),
    _: User = Depends(current_user),
    _rate: None = Depends(limited("tmdb-watch", 60, 60)),
) -> dict:
    """Which platforms carry a title in a country, with the link to the page that lists them. The title is only used to build the
    search links of the best-known platforms."""
    api_key = load_settings().tmdb_api_key
    if not api_key:
        raise HTTPException(status.HTTP_409_CONFLICT, "Configura primero la clave de TMDb en Ajustes")
    client = TmdbClient(api_key)
    try:
        found = await client.watch_providers(MediaKind(kind), id, country.upper(), title.strip())
        try:
            poster = await client.poster_url(MediaKind(kind), id)
        except TmdbError:
            poster = None                                    # the platforms are the answer; the poster is a nicety
        return {**found, "poster_url": poster}
    except TmdbNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "TMDb no conoce ese título") from exc
    except TmdbError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()


def _key() -> str:
    api_key = load_settings().tmdb_api_key
    if not api_key:
        raise HTTPException(status.HTTP_409_CONFLICT, "Configura primero la clave de TMDb en Ajustes")
    return api_key


@router.get("/recommendations")
async def recommendations(
    id: int = Query(ge=1, le=999_999_999),
    kind: Literal["movie", "tv"] = "movie",
    country: Country | None = None,
    only_available: bool = False,
    _: User = Depends(current_user),
    _rate: None = Depends(limited("tmdb-reco", 60, 60)),
) -> list[dict]:
    """Titles related to one the person already found, for choosing what to look at next."""
    client = TmdbClient(_key())
    try:
        found = await client.recommendations(MediaKind(kind), id, limit=24 if country and only_available else 12)
        return await _with_platforms(client, found, country, only_available, 12)
    except TmdbNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "TMDb no conoce ese título") from exc
    except TmdbError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()


@router.get("/trending")
async def trending(
    kind: Literal["movie", "tv", "any"] = "any",
    country: Country | None = None,
    only_available: bool = False,
    provider_id: str | None = Query(default=None, pattern=_PROVIDERS),
    _: User = Depends(current_user),
    _rate: None = Depends(limited("tmdb-trending", 60, 60)),
) -> list[dict]:
    """What is popular on TMDb this week."""
    client = TmdbClient(_key())
    try:
        found = await client.trending(None if kind == "any" else MediaKind(kind), limit=_pool(country, only_available, _ids(provider_id), 12))
        return await _with_platforms(client, found, country, only_available, 12, _ids(provider_id))
    except TmdbError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()


@router.get("/providers")
async def platforms(country: Country, _: User = Depends(current_user), _rate: None = Depends(limited("tmdb-providers", 60, 60))) -> list[dict]:
    """The streaming platforms of a country, most popular first, for the platform filter."""
    client = TmdbClient(_key())
    try:
        return await client.providers(country.upper())
    except TmdbError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()


@router.get("/discover")
async def on_platform(
    provider_id: str = Query(pattern=_PROVIDERS),
    country: Country = "ES",
    kind: Literal["movie", "tv", "any"] = "any",
    _: User = Depends(current_user),
    _rate: None = Depends(limited("tmdb-discover", 60, 60)),
) -> list[dict]:
    """What is most popular on one or more platforms in a country."""
    client = TmdbClient(_key())
    try:
        found = await client.discover(None if kind == "any" else MediaKind(kind), _ids(provider_id) or [], country.upper())
        return await _with_platforms(client, found, country, False, 20)
    except TmdbError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()


class _Title(BaseModel):
    id: int = Field(ge=1, le=999_999_999)
    kind: Literal["movie", "tv"]


class _Availability(BaseModel):
    country: Country
    titles: list[_Title] = Field(max_length=200)


@router.post("/availability")
async def availability(body: _Availability, _: User = Depends(current_user), _rate: None = Depends(limited("tmdb-availability", 10, 60))) -> dict[str, list[dict]]:
    """The platforms that carry each title in a country, keyed "kind:id". A title whose lookup fails is left out rather than reported as on none."""
    client = TmdbClient(_key())
    gate = asyncio.Semaphore(8)
    out: dict[str, list[dict]] = {}

    async def one(title: _Title) -> None:
        async with gate:
            try:
                found = await client.watch_providers(MediaKind(title.kind), title.id, body.country.upper(), "")
            except TmdbError:
                return
        seen = {p["id"]: {"id": p["id"], "name": p["name"], "logo_url": p.get("logo_url")} for group in found["groups"].values() for p in group if p.get("id")}
        out[f"{title.kind}:{title.id}"] = list(seen.values())

    try:
        await asyncio.gather(*(one(t) for t in {(t.kind, t.id): t for t in body.titles}.values()))
        return out
    finally:
        await client.aclose()
