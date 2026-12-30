"""New titles on the streaming platforms, from JustWatch (the data behind justwatch.com/es/peliculas/nuevo).

TMDb has no "added to the platform" date, JustWatch does: its `newTitles` query lists what a platform added on a given day. The API is
public but undocumented, so every answer is cached and a failure is a plain `JustWatchError` the callers turn into a message.
The ids of the platforms are the same ones TMDb uses for its watch providers (Netflix 8, Prime Video 119...).
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

import httpx

API = "https://apis.justwatch.com/graphql"
SITE = "https://www.justwatch.com"
IMAGES = "https://images.justwatch.com"

# the language JustWatch names the titles in, by country; English for the countries not listed
LANGUAGES = {"ES": "es", "MX": "es", "AR": "es", "CO": "es", "CL": "es", "PE": "es", "FR": "fr", "DE": "de", "IT": "it", "PT": "pt", "BR": "pt"}

Kind = Literal["any", "movie", "tv"]
OFFER_ORDER = ("flatrate", "free", "ads", "rent", "buy")
MONETIZATION = {"flatrate": "FLATRATE", "free": "FREE", "ads": "ADS", "rent": "RENT", "buy": "BUY"}

_PACKAGES = """query($country: Country!){ packages(country: $country, platform: WEB, includeAddons: false){
  packageId clearName shortName icon(profile: S100) monetizationTypes } }"""

_CONTENT = "title fullPath originalReleaseYear posterUrl(profile: S332, format: JPG) externalIds { tmdbId }"
_OFFERS = "offers(country: $country, platform: WEB, filter: {packages: $pk}){ monetizationType }"
_NEW = (
    "query($country: Country!, $language: Language!, $date: Date!, $filter: TitleFilter, $first: Int!, $pk: [String!]){"
    " newTitles(country: $country, date: $date, filter: $filter, first: $first, priceDrops: false, pageType: NEW){"
    " edges { node { __typename"
    f" ... on Movie {{ content(country: $country, language: $language){{ {_CONTENT} }} {_OFFERS} }}"
    f" ... on Season {{ content(country: $country, language: $language){{ title }} {_OFFERS}"
    f" show {{ content(country: $country, language: $language){{ {_CONTENT} }} }} }}"
    " } } } }"
)


class JustWatchError(RuntimeError):
    pass


class _Cache:
    def __init__(self, ttl: float, size: int = 500):
        self._ttl, self._size = ttl, size
        self._items: dict[tuple, tuple[float, Any]] = {}

    def get(self, key: tuple) -> Any | None:
        hit = self._items.get(key)
        if hit and time.monotonic() - hit[0] < self._ttl:
            return hit[1]
        self._items.pop(key, None)
        return None

    def put(self, key: tuple, value: Any) -> None:
        if len(self._items) >= self._size:
            self._items.pop(next(iter(self._items)))
        self._items[key] = (time.monotonic(), value)

    def clear(self) -> None:
        self._items.clear()


_PACKAGE_CACHE = _Cache(24 * 3600, 50)          # the platforms of a country hardly ever change
_NEW_CACHE = _Cache(20 * 60)                    # what a platform added on a day: a new batch shows up through the day


def language_for(country: str) -> str:
    return LANGUAGES.get(country.upper(), "en")


def _image(path: str | None) -> str | None:
    return f"{IMAGES}{path}" if path else None


def _title(node: dict, country: str) -> dict | None:
    """One `newTitles` node in the shape the panel uses, or None when it has no TMDb id (the rest of the panel works from that id).
    A new season is shown as its series, with the season on the side."""
    if node.get("__typename") == "Season":
        show = (node.get("show") or {}).get("content") or {}
        content, season = show, ((node.get("content") or {}).get("title") or "")
        kind = "tv"
    else:
        content, season, kind = node.get("content") or {}, "", "movie"
    tmdb = str((content.get("externalIds") or {}).get("tmdbId") or "")
    if not content.get("title") or not tmdb.isdigit():
        return None
    path = content.get("fullPath") or ""
    types = {str(o.get("monetizationType") or "").lower() for o in node.get("offers") or []}
    offer = next((m for m in OFFER_ORDER if m in types), None)         # how this platform carries it: the one a person would pick first
    return {"id": int(tmdb), "kind": kind, "title": content["title"], "year": content.get("originalReleaseYear"), "overview": "",
            "poster_url": _image(content.get("posterUrl")), "season": season, "offer": offer, "justwatch_url": f"{SITE}{path}" if path else None}


class JustWatchClient:
    def __init__(self, *, client: httpx.AsyncClient | None = None):
        self._client = client or httpx.AsyncClient(timeout=20, headers={"User-Agent": "Mozilla/5.0 (AutoUploadrr)", "Accept": "application/json"})

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _query(self, query: str, variables: dict) -> dict:
        try:
            resp = await self._client.post(API, json={"query": query, "variables": variables})
        except httpx.HTTPError as exc:
            raise JustWatchError(f"JustWatch no responde ({type(exc).__name__})") from exc
        if resp.status_code != 200:
            raise JustWatchError(f"JustWatch devolvió {resp.status_code}")
        body = resp.json()
        if body.get("errors") or not isinstance(body.get("data"), dict):
            raise JustWatchError("JustWatch no entendió la consulta (¿han cambiado su API?)")
        return body["data"]

    async def packages(self, country: str) -> list[dict]:
        """The platforms of a country: {id, name, short, logo_url, monetization}."""
        country = country.upper()
        found = _PACKAGE_CACHE.get((country,))
        if found is None:
            data = await self._query(_PACKAGES, {"country": country})
            found = [{"id": p["packageId"], "name": (p.get("clearName") or "").strip(), "short": p["shortName"], "monetization": [m.lower() for m in p.get("monetizationTypes") or []],
                      "logo_url": _image((p.get("icon") or "").replace("{format}", "webp")) if p.get("icon") else None}
                     for p in data.get("packages") or [] if p.get("shortName")]
            _PACKAGE_CACHE.put((country,), found)
        return found

    async def new_titles(self, country: str, short: str, day: date, *, kind: Kind = "any", monetization: str | None = None, first: int = 60) -> list[dict]:
        """What one platform added on one day, newest listing first."""
        country = country.upper()
        key = (country, short, day.isoformat(), kind, monetization, first)
        found = _NEW_CACHE.get(key)
        if found is None:
            types = ["MOVIE", "SHOW"] if kind == "any" else ["MOVIE"] if kind == "movie" else ["SHOW"]
            flt: dict[str, Any] = {"packages": [short], "objectTypes": types}
            if monetization in MONETIZATION:
                flt["monetizationTypes"] = [MONETIZATION[monetization]]
            data = await self._query(_NEW, {"country": country, "language": language_for(country), "date": day.isoformat(), "filter": flt, "first": first, "pk": [short]})
            found, seen = [], set()
            for edge in (data.get("newTitles") or {}).get("edges") or []:
                title = _title(edge.get("node") or {}, country)
                if title and (title["kind"], title["id"]) not in seen:          # two seasons of a series land as one title
                    seen.add((title["kind"], title["id"]))
                    found.append(title)
            _NEW_CACHE.put(key, found)
        return found

    async def feed(self, country: str, shorts: list[str], *, days: int = 3, kind: Kind = "any", monetization: str | None = None) -> list[dict]:
        """The page of "new": per day (today first), per platform, what it added. Days and platforms with nothing are left out.
        With no platform chosen the country's main ones are used."""
        packages = await self.packages(country)
        chosen = [p for p in packages if p["short"] in shorts] if shorts else packages[:8]
        today = datetime.now(UTC).date()
        gate = asyncio.Semaphore(6)

        async def one(day: date, platform: dict) -> tuple[date, dict, list[dict]]:
            async with gate:
                try:
                    return day, platform, await self.new_titles(country, platform["short"], day, kind=kind, monetization=monetization)
                except JustWatchError:
                    return day, platform, []              # one platform failing must not blank the whole page

        done = await asyncio.gather(*(one(today - timedelta(days=d), p) for d in range(days) for p in chosen))
        if chosen and not any(titles for _, _, titles in done):
            await self.new_titles(country, chosen[0]["short"], today, kind=kind, monetization=monetization)       # all empty: raises if JustWatch is down
        out: list[dict] = []
        for day in sorted({d for d, _, _ in done}, reverse=True):
            groups = [{"platform": {k: p[k] for k in ("id", "name", "logo_url")}, "titles": titles} for d, p, titles in done if d == day and titles]
            if groups:
                out.append({"date": day.isoformat(), "groups": groups})
        return out
