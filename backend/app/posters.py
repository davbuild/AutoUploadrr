"""A poster for a title that its own source gave none for (most streaming services expose no artwork), from TMDb when a key is configured."""

from __future__ import annotations

import httpx

from app.settings_store import load_settings
from app.uploader.models import MediaKind
from app.uploader.tmdb import TmdbClient, TmdbError


async def lookup(name: str, year: int | None, series: bool) -> str | None:
    """The best TMDb match's poster address, or None: no key, no match, or TMDb unreachable (a poster is never worth failing for)."""
    key = load_settings().tmdb_api_key
    if not key or not name.strip():
        return None
    client = TmdbClient(key)
    try:
        hits = await client.search(name.strip(), MediaKind.TV if series else MediaKind.MOVIE, None if series else year, limit=1)
    except (TmdbError, httpx.HTTPError):
        return None
    finally:
        await client.aclose()
    return hits[0].get("poster_url") if hits else None
