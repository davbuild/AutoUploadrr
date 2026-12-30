from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from app.uploader.models import MediaKind, MediaMetadata
from app.uploader.naming import title_candidates

API = "https://api.themoviedb.org/3"
IMAGE_BASE = "https://image.tmdb.org/t/p/w500"
THUMB_BASE = "https://image.tmdb.org/t/p/w92"


def _spanish_title(translations: dict | None) -> str | None:
    """The title TMDb has for Spain (es-ES), if it has one."""
    for item in (translations or {}).get("translations") or []:
        if item.get("iso_3166_1") == "ES" and item.get("iso_639_1") == "es":
            return ((item.get("data") or {}).get("title") or (item.get("data") or {}).get("name") or "").strip() or None
    return None


class TmdbError(RuntimeError):
    pass


class TmdbNotFound(TmdbError):
    """The request worked but TMDb has no such title/id (as opposed to a bad key or an outage)."""


def _trailer_url(videos: dict | None) -> str | None:
    """Best YouTube trailer: official first, then Spanish or English, then whatever is left."""
    results = [v for v in (videos or {}).get("results", []) if v.get("site") == "YouTube" and v.get("type") == "Trailer" and v.get("key")]
    if not results:
        return None
    best = max(results, key=lambda v: (bool(v.get("official")), v.get("iso_639_1") in ("es", "en")))
    return f"https://www.youtube.com/watch?v={best['key']}"


def _endpoint(kind: MediaKind) -> str:
    return "tv" if kind is MediaKind.TV else "movie"


class _TtlCache:
    """TMDb's streaming data changes slowly and every filtered list asks for a dozen titles, so answers are kept for a few hours."""

    def __init__(self, ttl: float = 6 * 3600, size: int = 2000):
        self._ttl, self._size = ttl, size
        self._items: dict[tuple, tuple[float, dict]] = {}

    def get(self, key: tuple) -> dict | None:
        hit = self._items.get(key)
        if hit and time.monotonic() - hit[0] < self._ttl:
            return hit[1]
        self._items.pop(key, None)
        return None

    def put(self, key: tuple, value: dict) -> None:
        if len(self._items) >= self._size:
            self._items.pop(next(iter(self._items)))        # the oldest
        self._items[key] = (time.monotonic(), value)

    def clear(self) -> None:
        self._items.clear()


_PROVIDER_CACHE = _TtlCache()
_POSTER_CACHE: dict[tuple[str, int], str | None] = {}
_PLATFORM_LIST_CACHE = _TtlCache(ttl=24 * 3600, size=100)       # the platforms of a country hardly ever change


def _hit(r: dict, endpoint: str) -> dict:
    """One title of a TMDb list in the shape the panel uses (the popularity stays until the caller has sorted)."""
    date = r.get("release_date") or r.get("first_air_date") or ""
    poster = r.get("poster_path")
    return {
        "id": r["id"],
        "kind": endpoint,
        "title": r.get("title") or r.get("name") or "",
        "year": int(date[:4]) if date[:4].isdigit() else None,
        "overview": (r.get("overview") or "")[:240],
        "poster_url": f"{THUMB_BASE}{poster}" if poster else None,
        "_popularity": r.get("popularity") or 0,
    }


def _public(items: list[dict]) -> list[dict]:
    return [{k: v for k, v in item.items() if k != "_popularity"} for item in items]


class TmdbClient:
    def __init__(self, api_key: str, *, client: httpx.AsyncClient | None = None):
        # TMDb has two credentials: the v4 "read access token" (a JWT, sent as Bearer) and the
        # classic v3 key (32 hex chars, sent as the api_key query parameter).
        api_key = api_key.strip()
        self._headers = {"accept": "application/json"}
        self._auth_params: dict[str, str] = {}
        if api_key.startswith("eyJ"):
            self._headers["Authorization"] = f"Bearer {api_key}"
        else:
            self._auth_params["api_key"] = api_key
        self._client = client or httpx.AsyncClient(timeout=20)

    async def _get(self, path: str, **params: Any) -> dict:
        resp = await self._client.get(
            f"{API}{path}", headers=self._headers, params={**params, **self._auth_params}
        )
        if resp.status_code == 401:
            raise TmdbError("TMDb rejected the API key (401): check it in Settings")
        if resp.status_code == 404:
            raise TmdbNotFound(f"TMDb has nothing at {path}")
        if resp.status_code != 200:
            raise TmdbError(f"TMDb {path} returned {resp.status_code}")
        return resp.json()

    async def _search(self, endpoint: str, title: str, year: int | None) -> int | None:
        query: dict[str, object] = {"query": title}
        if year:
            query["year" if endpoint == "movie" else "first_air_date_year"] = year
        results = (await self._get(f"/search/{endpoint}", **query)).get("results") or []
        return results[0]["id"] if results else None

    async def _details(self, meta: MediaMetadata, endpoint: str, tmdb_id: int) -> MediaMetadata:
        details = await self._get(f"/{endpoint}/{tmdb_id}", append_to_response="external_ids,videos,translations")
        external = details.get("external_ids") or {}
        imdb = external.get("imdb_id") or ""
        date = details.get("release_date") or details.get("first_air_date") or ""
        poster = details.get("poster_path")
        return meta.model_copy(
            update={
                "kind": MediaKind.TV if endpoint == "tv" else MediaKind.MOVIE,
                "tmdb_id": tmdb_id,
                "imdb_id": int(imdb.removeprefix("tt")) if imdb.startswith("tt") else None,
                "tvdb_id": external.get("tvdb_id"),
                "title": details.get("title") or details.get("name") or meta.title,
                "title_es": _spanish_title(details.get("translations")),
                "original_title": details.get("original_title") or details.get("original_name") or None,
                "year": int(date[:4]) if date[:4].isdigit() else meta.year,
                "overview": details.get("overview"),
                "poster_url": f"{IMAGE_BASE}{poster}" if poster else None,
                "trailer_url": _trailer_url(details.get("videos")),
            }
        )

    async def aired_episodes(self, tv_id: int, season: int, today: str | None = None) -> int | None:
        """How many episodes of a season have aired by `today` (ISO date, default: today), or None when TMDb cannot say."""
        from datetime import date

        limit = today or date.today().isoformat()
        try:
            episodes = (await self._get(f"/tv/{tv_id}/season/{season}")).get("episodes") or []
        except TmdbError:
            return None
        dated = [e for e in episodes if e.get("air_date")]
        if not dated:
            return None
        return sum(1 for e in dated if e["air_date"] <= limit)

    async def enrich(self, meta: MediaMetadata) -> MediaMetadata:
        """Find the title on TMDb, trying cleaned variants, with and without year, movie and tv."""
        order = ("tv", "movie") if meta.kind is MediaKind.TV else ("movie", "tv")
        years = (meta.year, None) if meta.year else (None,)
        for endpoint in order:
            for query in title_candidates(meta.title):
                for year in years:
                    tmdb_id = await self._search(endpoint, query, year)
                    if tmdb_id:
                        return await self._details(meta, endpoint, tmdb_id)
        raise TmdbNotFound(f"No TMDb match for {meta.title!r} ({meta.year})")

    async def search(self, query: str, kind: MediaKind | None = None, year: int | None = None, limit: int = 10) -> list[dict]:
        """Candidate titles for a free-text query, for picking the right one by hand.

        With no ``kind`` both movies and series are searched and merged by popularity; with one, TMDb's
        own relevance order is kept.
        """
        endpoints = ("movie", "tv") if kind is None else (_endpoint(kind),)
        found: list[dict] = []
        for endpoint in endpoints:
            params: dict[str, object] = {"query": query}
            if year:
                params["year" if endpoint == "movie" else "first_air_date_year"] = year
            for r in (await self._get(f"/search/{endpoint}", **params)).get("results") or []:
                found.append(_hit(r, endpoint))
        if len(endpoints) > 1:
            found.sort(key=lambda item: -item["_popularity"])
        return [{k: v for k, v in item.items() if k != "_popularity"} for item in found[:limit]]

    async def recommendations(self, kind: MediaKind, tmdb_id: int, limit: int = 12) -> list[dict]:
        """Titles people who liked this one also liked; TMDb's "similar" list when it has no recommendations yet."""
        endpoint = _endpoint(kind)
        results = (await self._get(f"/{endpoint}/{tmdb_id}/recommendations")).get("results") or []
        if not results:
            results = (await self._get(f"/{endpoint}/{tmdb_id}/similar")).get("results") or []
        return _public([_hit(r, endpoint) for r in results[:limit]])

    async def trending(self, kind: MediaKind | None = None, limit: int = 12) -> list[dict]:
        """What is popular this week, movies and series together unless a kind is given."""
        path = "all" if kind is None else _endpoint(kind)
        results = (await self._get(f"/trending/{path}/week")).get("results") or []
        hits = [_hit(r, r.get("media_type") or path) for r in results if (r.get("media_type") or path) in ("movie", "tv")]
        return _public(hits[:limit])

    async def tvdb_id(self, tmdb_id: int) -> int | None:
        """The TVDB id of a series (Sonarr identifies series by it)."""
        value = (await self._get(f"/tv/{tmdb_id}/external_ids")).get("tvdb_id")
        return int(value) if isinstance(value, int) and value > 0 else None

    async def imdb_of_series(self, tmdb_id: int) -> int | None:
        """The IMDb id of a series (no "tt"), or None."""
        imdb = (await self._get(f"/tv/{tmdb_id}/external_ids")).get("imdb_id") or ""
        return int(imdb[2:]) if imdb.startswith("tt") and imdb[2:].isdigit() else None

    async def watch_providers(self, kind: MediaKind, tmdb_id: int, country: str, title: str = "") -> dict:
        """Where a title can be watched in one country (data supplied by JustWatch through TMDb)."""
        from app.uploader.platforms import shape
        endpoint = _endpoint(kind)
        results = _PROVIDER_CACHE.get((endpoint, tmdb_id))
        if results is None:                                  # every country comes in one answer, so one call serves them all
            results = (await self._get(f"/{endpoint}/{tmdb_id}/watch/providers")).get("results") or {}
            _PROVIDER_CACHE.put((endpoint, tmdb_id), results)
        return shape(results.get(country) or {}, country, title)

    async def poster_url(self, kind: MediaKind, tmdb_id: int) -> str | None:
        """The small poster of a title, or None when it has none."""
        endpoint = _endpoint(kind)
        key = (endpoint, tmdb_id)
        if key in _POSTER_CACHE:
            return _POSTER_CACHE[key]
        poster = (await self._get(f"/{endpoint}/{tmdb_id}")).get("poster_path")
        url = f"{THUMB_BASE}{poster}" if poster else None
        if len(_POSTER_CACHE) >= 2000:
            _POSTER_CACHE.pop(next(iter(_POSTER_CACHE)))
        _POSTER_CACHE[key] = url
        return url

    async def providers(self, country: str) -> list[dict]:
        """The streaming platforms of a country (movies and series together), most popular first: [{id, name, logo_url}]."""
        cached = _PLATFORM_LIST_CACHE.get(("providers", country))
        if cached is None:
            merged: dict[int, dict] = {}
            for endpoint in ("movie", "tv"):
                for p in (await self._get(f"/watch/providers/{endpoint}", watch_region=country)).get("results") or []:
                    pid = p.get("provider_id")
                    if not isinstance(pid, int) or pid in merged:
                        continue
                    logo = p.get("logo_path")
                    priority = (p.get("display_priorities") or {}).get(country, p.get("display_priority", 999))
                    merged[pid] = {"id": pid, "name": str(p.get("provider_name") or ""), "logo_url": f"{THUMB_BASE}{logo}" if logo else None, "_priority": priority}
            cached = {"items": sorted(merged.values(), key=lambda p: (p["_priority"], p["name"]))}
            _PLATFORM_LIST_CACHE.put(("providers", country), cached)
        return [{k: v for k, v in p.items() if k != "_priority"} for p in cached["items"]]

    async def discover(self, kind: MediaKind | None, provider_ids: list[int], country: str, limit: int = 20) -> list[dict]:
        """The most popular titles any of these platforms carries in a country (included in the subscription, free or with ads)."""
        endpoints = ("movie", "tv") if kind is None else (_endpoint(kind),)
        found: list[dict] = []
        for endpoint in endpoints:
            data = await self._get(f"/discover/{endpoint}", with_watch_providers="|".join(str(i) for i in provider_ids), watch_region=country,
                                   with_watch_monetization_types="flatrate|free|ads", sort_by="popularity.desc")
            found += [_hit(r, endpoint) for r in data.get("results") or []]
        found.sort(key=lambda item: -item["_popularity"])
        return _public(found[:limit])

    async def with_platforms(self, hits: list[dict], country: str, *, only_available: bool, limit: int, provider_ids: list[int] | None = None) -> list[dict]:
        """Add to each title the names of the platforms that carry it in `country`; with `only_available`, drop the titles that none carries,
        and with `provider_ids` keep only the ones that at least one of those platforms carries. A title whose lookup failed is kept (without
        the list) rather than dropped on a guess, except when platforms were asked for."""
        gate = asyncio.Semaphore(8)

        async def one(hit: dict) -> dict:
            async with gate:
                try:
                    found = await self.watch_providers(MediaKind(hit["kind"]), hit["id"], country, hit["title"])
                except TmdbError:
                    return {**hit, "platforms": None}
            names = [p["name"] for group in found["groups"].values() for p in group]
            ids = [p.get("id") for group in found["groups"].values() for p in group]
            icons = list({p["id"]: {"id": p["id"], "name": p["name"], "logo_url": p.get("logo_url")} for group in found["groups"].values() for p in group if p.get("id")}.values())
            return {**hit, "platforms": list(dict.fromkeys(names))[:6] if found["available"] else [], "platform_icons": icons[:8] if found["available"] else [], "_ids": ids}

        annotated = list(await asyncio.gather(*(one(h) for h in hits)))
        if provider_ids:
            annotated = [h for h in annotated if set(provider_ids) & set(h.get("_ids", []))]
        annotated = [{k: v for k, v in h.items() if k != "_ids"} for h in annotated]
        if only_available:
            annotated = [h for h in annotated if h["platforms"] is None or h["platforms"]]
        return list(annotated)[:limit]

    async def by_id(self, meta: MediaMetadata, kind: MediaKind, tmdb_id: int) -> MediaMetadata:
        """Fill the metadata from a TMDb id the user supplied."""
        return await self._details(meta, _endpoint(kind), tmdb_id)

    async def aclose(self) -> None:
        await self._client.aclose()
