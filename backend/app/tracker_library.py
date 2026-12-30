"""What each tracker has of the Radarr/Sonarr library: what was uploaded, and what still could be."""

from __future__ import annotations

import posixpath
from typing import Any

from sqlalchemy import select

from app.arr import ArrClient, ArrConfig
from app.db import session_scope
from app.orm import Job
from app.pathmaps import PathMap, translate
from app.romm import RommClient, RommConfig, platform_key, rom_path
from app.uploader.games import PACK_PLATFORMS, PLATFORMS


def _meta(job: Job) -> dict:
    return (job.release or {}).get("meta") or {}


def uploads_of(tracker: str, owner: int | None = None) -> list[dict]:
    """Every successful upload to a tracker made by AutoUploadrr, newest first (only one person's when `owner` is given)."""
    found = []
    with session_scope() as db:
        query = select(Job).order_by(Job.id.desc())
        if owner is not None:
            query = query.where(Job.created_by == owner)
        for job in db.scalars(query):
            result = next((r for r in job.results or [] if r.get("tracker") == tracker and r.get("ok")), None)
            if result is None:
                continue
            meta = _meta(job)
            found.append({
                "job_id": job.id, "name": str((job.release or {}).get("name") or meta.get("title") or job.source), "title": meta.get("title"),
                "kind": {"tv": "tv", "game": "game"}.get(str(meta.get("kind")), "movie"), "tmdb_id": meta.get("tmdb_id"), "season": meta.get("season"),
                "igdb_id": meta.get("igdb_id"), "platform_key": meta.get("platform_key"),
                "episode": meta.get("episode"), "url": result.get("url"), "at": job.updated_at.isoformat() if job.updated_at else None,
            })
    return found


def counts(owner: int | None = None) -> dict[str, int]:
    """How many uploads each tracker has received through this app."""
    out: dict[str, int] = {}
    with session_scope() as db:
        query = select(Job)
        if owner is not None:
            query = query.where(Job.created_by == owner)
        for job in db.scalars(query):
            for r in job.results or []:
                if r.get("ok"):
                    out[r["tracker"]] = out.get(r["tracker"], 0) + 1
    return out


def _uploaded_index(tracker: str, owner: int | None) -> dict[tuple[str, int, int | None], dict]:
    """(kind, tmdb id, season) -> the upload. An episode of a season counts for that season."""
    index: dict[tuple[str, int, int | None], dict] = {}
    for u in uploads_of(tracker, owner):
        if not u["tmdb_id"]:
            continue
        index.setdefault((u["kind"], int(u["tmdb_id"]), u["season"] if u["kind"] == "tv" else None), u)
    return index


def _season_folder(paths: list[str]) -> str:
    folders = {posixpath.dirname(p.replace("\\", "/")) for p in paths}
    return folders.pop() if len(folders) == 1 else ""


async def library(tracker: str, kind: str, config: ArrConfig, maps: list[PathMap], owner: int | None = None) -> list[dict]:
    """The library's movies (kind "radarr") or seasons (kind "sonarr") that have files, each marked with the upload to the tracker, if there is one."""
    index = _uploaded_index(tracker, owner)
    client = ArrClient(kind, config)                                    # type: ignore[arg-type]
    rows: list[dict[str, Any]] = []
    try:
        if kind == "radarr":
            for m in await client.movies():
                file = m.get("movieFile") or {}
                if not m.get("hasFile") or not file.get("path") or not m.get("tmdbId"):
                    continue
                path = translate(str(file["path"]), maps)
                rows.append({"key": f"m{m['id']}", "kind": "movie", "tmdb_id": int(m["tmdbId"]), "season": None, "title": m.get("title"), "year": m.get("year"),
                             "path": path, "episodes": None, "uploaded": index.get(("movie", int(m["tmdbId"]), None))})
        else:
            for s in await client.all_series():
                if not s.get("tmdbId"):
                    continue
                files = [f for f in await client.episode_files(int(s["id"]))]
                by_season: dict[int, list[str]] = {}
                for f in files:
                    by_season.setdefault(int(f.get("seasonNumber") or 0), []).append(translate(str(f.get("path") or ""), maps))
                stats = {int(x.get("seasonNumber", 0)): (x.get("statistics") or {}) for x in s.get("seasons") or []}
                for season, paths in sorted(by_season.items()):
                    st = stats.get(season, {})
                    rows.append({"key": f"s{s['id']}-{season}", "kind": "tv", "tmdb_id": int(s["tmdbId"]), "season": season, "title": s.get("title"), "year": s.get("year"),
                                 "path": _season_folder(paths) or None,
                                 "episodes": {"have": len(paths), "total": int(st.get("episodeCount") or len(paths))},
                                 "uploaded": index.get(("tv", int(s["tmdbId"]), season))})
    finally:
        await client.aclose()
    return rows


def _game_index(tracker: str, owner: int | None) -> tuple[dict[int, dict], dict[str, dict]]:
    """What was uploaded of the games: by IGDB id (one game) and by platform key (a whole system's set, whose title is the system's name)."""
    by_game: dict[int, dict] = {}
    by_platform: dict[str, dict] = {}
    for u in uploads_of(tracker, owner):
        if u["kind"] != "game":
            continue
        if u["igdb_id"]:
            by_game.setdefault(int(u["igdb_id"]), u)
        elif u["platform_key"]:
            by_platform.setdefault(str(u["platform_key"]), u)
    return by_game, by_platform


def _as_pack(mode: str, key: str | None) -> bool:
    return mode == "platform" or (mode == "auto" and key in PACK_PLATFORMS)


async def romm_library(tracker: str, config: RommConfig, owner: int | None = None) -> list[dict]:
    """RomM's games ready to upload, each marked with the upload to the tracker, if there is one. By the configured mode a row is one game or a
    whole system (its folder, with every ROM of it); a system RomM has no IGDB id for, or that the trackers have no ids for, is left out."""
    by_game, by_platform = _game_index(tracker, owner)
    client = RommClient(config)
    try:
        platforms = {int(p["id"]): p for p in await client.platforms()}
        roms = await client.roms()
    finally:
        await client.aclose()
    rows: list[dict[str, Any]] = []
    packs: dict[int, dict[str, Any]] = {}
    for rom in roms:
        platform = platforms.get(int(rom.get("platform_id") or 0))
        key = platform_key(platform) if platform else None
        if platform is None or key is None or not rom.get("fs_name"):
            continue
        path = rom_path(config.library_path, rom)
        if _as_pack(config.upload_mode, key):
            row = packs.setdefault(int(platform["id"]), {
                "key": f"p{platform['id']}", "kind": "game", "igdb_id": None, "platform_key": key, "platform": PLATFORMS[key][0],
                "title": PLATFORMS[key][0], "year": None, "path": posixpath.dirname(path), "episodes": {"have": 0, "total": 0}, "pack": True,
                "uploaded": by_platform.get(key)})
            row["episodes"]["have"] += 1
            row["episodes"]["total"] += 1
        else:
            igdb = int(rom["igdb_id"]) if rom.get("igdb_id") else None
            rows.append({"key": f"g{rom['id']}", "kind": "game", "igdb_id": igdb, "platform_key": key, "platform": PLATFORMS[key][0],
                         "title": rom.get("name") or posixpath.splitext(str(rom["fs_name"]))[0], "year": None, "path": path, "episodes": None, "pack": False,
                         "uploaded": by_game.get(igdb) if igdb else None})
    rows.extend(packs.values())
    rows.sort(key=lambda r: (str(r["platform"]), str(r["title"]).lower()))
    return rows
