"""Which titles of the new-releases page the person already has: uploaded, in the Radarr/Sonarr library, or with a job."""

from __future__ import annotations

import re
import time

from sqlalchemy import select

from app.arr import ArrClient, ArrConfig, ArrError
from app.db import session_scope
from app.orm import Job, JobStatus
from app.settings_store import load_settings

_RANK = {"uploaded": 3, "library": 2, "job": 1}
_ARR_TTL = 60.0
_arr_cache: tuple[float, dict] | None = None

Entry = tuple[str, int | None]                      # (state, season; None = the whole title)
Index = dict[tuple[str, int | str], list[Entry]]       # (kind, tmdb id), or ("title", "normalized title (year)") for jobs without an id


def _add(index: Index, kind: str, tmdb: object, state: str, season: object = None) -> None:
    try:
        key = (kind, int(tmdb))                     # type: ignore[call-overload]
    except (TypeError, ValueError):
        return
    try:
        number = int(season) if season is not None and str(season) != "" else None     # type: ignore[call-overload]
    except (TypeError, ValueError):
        number = None
    index.setdefault(key, []).append((state, number))


def _from_jobs(owner: int | None) -> Index:
    index: Index = {}
    skip = {JobStatus.FAILED.value, JobStatus.CANCELLED.value, JobStatus.DISCARDED.value}
    with session_scope() as db:
        query = select(Job)
        if owner is not None:
            query = query.where(Job.created_by == owner)
        for job in db.scalars(query):
            if job.status in skip:
                continue
            meta = (job.release or {}).get("meta") or {}
            pick = job.tmdb_pick or {}
            tmdb = pick.get("tmdb_id") or meta.get("tmdb_id")
            kind = "tv" if (pick.get("kind") or meta.get("kind")) == "tv" else "movie"
            if str(meta.get("kind")) == "game":
                continue
            uploaded = job.status in (JobStatus.DONE.value, JobStatus.ALREADY_ON_TRACKER.value) or any(r.get("ok") for r in job.results or [])
            state = "uploaded" if uploaded else "job"
            if tmdb:
                _add(index, kind, tmdb, state, meta.get("season") if kind == "tv" else None)
    return index


def _norm(text: str) -> str:
    return re.sub(r"\W+", " ", text.casefold()).strip()


async def _from_arr() -> Index:
    """What Radarr and Sonarr hold with files. A failing one is left out: this is a hint, not something the page depends on."""
    global _arr_cache
    if _arr_cache and time.monotonic() - _arr_cache[0] < _ARR_TTL:
        return _arr_cache[1]
    index: Index = {}
    settings = load_settings()
    for kind, config in (("radarr", settings.radarr), ("sonarr", settings.sonarr)):
        if not isinstance(config, ArrConfig) or not config.ready:
            continue
        client = ArrClient(kind, config)            # type: ignore[arg-type]
        try:
            if kind == "radarr":
                for m in await client.movies():
                    if m.get("hasFile"):
                        _add(index, "movie", m.get("tmdbId"), "library")
            else:
                for s in await client.all_series():
                    for season in s.get("seasons") or []:
                        if int((season.get("statistics") or {}).get("episodeFileCount") or 0) > 0:
                            _add(index, "tv", s.get("tmdbId"), "library", season.get("seasonNumber"))
        except ArrError:
            continue
        finally:
            await client.aclose()
    _arr_cache = (time.monotonic(), index)
    return index


async def build_index(owner: int | None) -> Index:
    index = await _from_arr()
    merged: Index = {k: list(v) for k, v in index.items()}
    for key, entries in _from_jobs(owner).items():
        merged.setdefault(key, []).extend(entries)
    return merged


def state_of(index: Index, kind: str, tmdb: int, season: str = "", title: str = "") -> str | None:
    """The best state of a title: "uploaded", "library" or "job", or None. A season label such as «Temporada 3» only matches that season
    (or an entry that covers the whole title)."""
    found = re.search(r"\d+", season or "")
    wanted = int(found.group()) if found else None
    best: str | None = None
    for state, number in index.get((kind, tmdb), []) + (index.get(("title", _norm(title)), []) if title else []):
        if wanted is not None and number is not None and number != wanted:
            continue
        if best is None or _RANK[state] > _RANK[best]:
            best = state
    return best


def mark(days: list[dict], index: Index) -> list[dict]:
    """Adds `have` to every title of the feed."""
    for day in days:
        for group in day["groups"]:
            for title in group["titles"]:
                title["have"] = state_of(index, title["kind"], title["id"], title.get("season") or "",
                                          f"{title['title']} ({title['year']})" if title.get("year") else str(title["title"]))
    return days
