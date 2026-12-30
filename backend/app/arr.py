"""Telling Radarr or Sonarr about a title AutoUploadrr has already prepared, so their library lists it, and letting them rename its files.

The title is added pointing at the folder that already holds the files, **unmonitored and without searching**, and the program is told to rescan
that folder so it registers what is there. Nothing is searched for or fetched; the files stay where AutoUploadrr keeps them (they may still be
seeding). When asked to, the program also renames those files to its naming format, which is how the upload gets well-named files. Both programs
share the v3 API: the key goes in the X-Api-Key header, and a title is added by looking it up (they fill in everything about it) and posting the
result back.
"""

from __future__ import annotations

import asyncio
import posixpath
import re
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field, field_validator

from app.pathmaps import PathMap

Kind = Literal["radarr", "sonarr"]


class ArrError(RuntimeError):
    """Never carries the API key or the full address: the message is built by hand."""


class ArrConfig(BaseModel):
    url: str
    api_key: str = ""                                        # stored encrypted, never returned by the API
    quality_profile_id: int = Field(default=0, ge=0)         # the program insists on one when adding a title
    rename_before_upload: bool = False                       # have the program rename the files to its format before anything is uploaded
    root_folder: str = Field(default="", max_length=500)    # one of the program's library folders
    move_to_library: bool = False                            # also have it import (move) the file into that folder, named by its formats
    tag: str = Field(default="autouploadrr", max_length=50)  # put on every title this app adds, so they can be told apart there; empty = none

    release_group: str = Field(default="AutoUploadrr", max_length=50)    # the "release group" the program lists for the files this app registers; empty = leave it

    @field_validator("release_group")
    @classmethod
    def _group(cls, v: str) -> str:
        return re.sub(r"[^\w.-]+", "", v)

    @field_validator("tag")
    @classmethod
    def _tag(cls, v: str) -> str:
        return _tag_label(v)

    @field_validator("url")
    @classmethod
    def _url(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        parts = urlsplit(v)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
            raise ValueError("la dirección debe ser http(s)://host:puerto, sin usuario ni contraseña")
        return v

    @property
    def ready(self) -> bool:
        return bool(self.url and self.api_key and self.quality_profile_id)


def _tag_label(text: str) -> str:
    """The programs only accept lowercase letters, digits and dashes in a tag."""
    return re.sub(r"[^a-z0-9-]+", "-", text.strip().lower()).strip("-")


def to_their_path(path: str, maps: list[PathMap]) -> str:
    """Our path as Radarr/Sonarr see it. The path maps are written theirs -> ours, so they are used backwards here."""
    path = path.replace("\\", "/")
    for m in maps:
        ours = m.target.rstrip("/\\").replace("\\", "/")
        if path == ours or path.startswith(ours + "/"):
            return m.source.rstrip("/\\") + path[len(ours):]
    return path


class _CommandFailed(ArrError):
    """A background command ended badly (as opposed to the program not answering at all)."""


class ArrClient:
    def __init__(self, kind: Kind, config: ArrConfig, *, client: httpx.AsyncClient | None = None, poll_every: float = 2.0, wait_up_to: float = 120.0):
        self.kind = kind
        self._cfg = config
        self._poll, self._limit = poll_every, wait_up_to
        self._client = client or httpx.AsyncClient(timeout=20)
        self._name = "Radarr" if kind == "radarr" else "Sonarr"

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _call(self, method: str, path: str, *, params: dict | None = None, json: Any = None, ok: tuple[int, ...] = (200,)) -> Any:
        try:
            resp = await self._client.request(method, f"{self._cfg.url}/api/v3{path}", params=params, json=json, headers={"X-Api-Key": self._cfg.api_key})
        except httpx.HTTPError as exc:
            raise ArrError(f"{self._name} no responde ({type(exc).__name__})") from None
        if resp.status_code == 401:
            raise ArrError(f"{self._name} rechazó la clave de API")
        if resp.status_code == 404:
            raise ArrError(f"{self._name} no tiene {path} (¿la dirección apunta al programa correcto?)")
        if resp.status_code not in ok:
            raise ArrError(f"{self._name} respondió {resp.status_code}: {_reason(resp)}")
        if not resp.content:                                    # a successful DELETE answers with nothing
            return None
        try:
            return resp.json()
        except ValueError:
            raise ArrError(f"{self._name} no devolvió JSON (¿la dirección es la del programa?)") from None

    async def status(self) -> dict:
        data = await self._call("GET", "/system/status")
        return {"app": str(data.get("appName") or self._name), "version": str(data.get("version") or "")}

    async def profiles(self) -> list[dict]:
        """The quality profiles to choose from (the program requires one when a title is added)."""
        found = await self._call("GET", "/qualityprofile")
        return [{"id": int(p["id"]), "name": str(p.get("name") or p["id"])} for p in found if "id" in p]

    async def _tag_ids(self) -> list[int]:
        """The id of the configured tag, created in the program when it is not there yet. Tagging is a nicety: if the program refuses, the title is
        still added, just without it."""
        label = self._cfg.tag
        if not label:
            return []
        try:
            found = next((t for t in await self._call("GET", "/tag") or [] if t.get("label") == label), None)
            if found is None:
                found = await self._call("POST", "/tag", json={"label": label}, ok=(200, 201))
            return [int(found["id"])]
        except (ArrError, KeyError, TypeError, ValueError):
            return []

    async def _set_group(self, item_id: int) -> None:
        """Put the configured release group on the files the program found in the title's folder (it overwrites what it guessed from the name).
        Best effort, like the tag: the program refusing it must not undo the title being added."""
        group = self._cfg.release_group
        if not group:
            return
        path, id_param = ("/moviefile", "movieId") if self.kind == "radarr" else ("/episodefile", "seriesId")
        try:
            for f in await self._call("GET", path, params={id_param: item_id}) or []:
                if f.get("releaseGroup") != group:
                    await self._call("PUT", f"{path}/{f['id']}", json={**f, "releaseGroup": group}, ok=(200, 202))
        except (ArrError, KeyError, TypeError):
            pass

    # -- Radarr -----------------------------------------------------------------------------------------------------

    async def add_movie(self, tmdb_id: int, folder: str | None) -> dict:
        """Register a movie. With a `folder` (a path as Radarr sees it) its files are there already; without one it goes to the library folder,
        and its own folder is named by Radarr."""
        link = f"{self._cfg.url}/movie/{tmdb_id}"
        existing = await self._call("GET", "/movie", params={"tmdbId": tmdb_id})
        if existing:
            return {"status": "exists", "link": link, "id": existing[0].get("id"), "path": str(existing[0].get("path") or ""),
                    "has_file": bool(existing[0].get("hasFile"))}
        found = await self._call("GET", "/movie/lookup", params={"term": f"tmdb:{tmdb_id}"})
        if not found:
            raise ArrError("Radarr no encuentra esa película")
        where = {"path": folder} if folder else {"rootFolderPath": self._cfg.root_folder}
        movie = {**found[0], **where, "qualityProfileId": self._cfg.quality_profile_id, "monitored": False,
                 "minimumAvailability": "released", "addOptions": {"searchForMovie": False}, "tags": await self._tag_ids()}
        created = await self._call("POST", "/movie", json=movie, ok=(200, 201))
        movie_id = created.get("id") if isinstance(created, dict) else None
        if movie_id:
            await self._run({"name": "RescanMovie", "movieIds": [movie_id]})
            await self._set_group(movie_id)
        return {"status": "added", "title": str(movie.get("title") or ""), "link": link, "id": movie_id,
                "path": (created.get("path") if isinstance(created, dict) else None) or folder or "", "has_file": False}

    # -- Sonarr -----------------------------------------------------------------------------------------------------

    async def lookup_tvdb(self, term: str) -> int | None:
        """The TVDB id Sonarr itself has for a `tmdb:<id>` or `imdb:<tt id>` term (its lookup needs no TheTVDB key)."""
        for hit in await self._call("GET", "/series/lookup", params={"term": term}) or []:
            value = hit.get("tvdbId")
            if isinstance(value, int) and value > 0:
                return value
        return None

    async def search_series(self, term: str, limit: int = 10) -> list[dict]:
        """Series matching a title, from Sonarr's own lookup (TheTVDB behind it, no key needed): [{tvdb_id, tmdb_id, title, year, overview, poster_url}]."""
        out: list[dict] = []
        for hit in (await self._call("GET", "/series/lookup", params={"term": term}) or [])[:limit]:
            tvdb = hit.get("tvdbId")
            if not isinstance(tvdb, int) or tvdb <= 0:
                continue
            poster = hit.get("remotePoster") or next((i.get("remoteUrl") for i in hit.get("images") or [] if i.get("coverType") == "poster" and i.get("remoteUrl")), None)
            tmdb = hit.get("tmdbId")
            out.append({"tvdb_id": tvdb, "tmdb_id": tmdb if isinstance(tmdb, int) and tmdb > 0 else None, "title": str(hit.get("title") or ""),
                        "year": hit.get("year") if isinstance(hit.get("year"), int) and hit["year"] > 0 else None,
                        "overview": str(hit.get("overview") or "")[:240],
                        "poster_url": poster if isinstance(poster, str) and poster.startswith("https://") else None})
        return out

    async def add_series(self, tvdb_id: int, folder: str | None, *, season_folder: bool = True) -> dict:
        """Register a series. With a `folder` its episodes are there already (`season_folder=False` keeps a renamed single episode in that folder
        instead of a new "Season 01" one inside it); without one it goes to the library folder."""
        existing = await self._call("GET", "/series", params={"tvdbId": tvdb_id})
        if existing:
            return {"status": "exists", "title": str(existing[0].get("title") or ""), "link": _series_link(self._cfg.url, existing[0]),
                    "id": existing[0].get("id"), "path": str(existing[0].get("path") or "")}
        found = await self._call("GET", "/series/lookup", params={"term": f"tvdb:{tvdb_id}"})
        if not found:
            raise ArrError("Sonarr no encuentra esa serie")
        where = {"path": folder} if folder else {"rootFolderPath": self._cfg.root_folder}
        series = {**found[0], **where, "qualityProfileId": self._cfg.quality_profile_id, "monitored": False, "seasonFolder": season_folder,
                  "addOptions": {"monitor": "none", "searchForMissingEpisodes": False, "searchForCutoffUnmetEpisodes": False},
                  "tags": await self._tag_ids()}
        language = await self._language_profile()
        if language is not None:
            series["languageProfileId"] = language
        created = await self._call("POST", "/series", json=series, ok=(200, 201))
        series_id = created.get("id") if isinstance(created, dict) else None
        if series_id:
            await self._run({"name": "RescanSeries", "seriesId": series_id})
            await self._set_group(series_id)
        return {"status": "added", "title": str(series.get("title") or ""), "link": _series_link(self._cfg.url, series), "id": series_id,
                "path": (created.get("path") if isinstance(created, dict) else None) or folder or ""}

    # -- renaming ---------------------------------------------------------------------------------------------------

    async def rename(self, item_id: int) -> dict:
        """Have the program rename the files of one movie or series to its naming format and wait until it has. Returns the files as the
        program lists them afterwards (their paths) and how many were renamed; a title whose files are already well named renames nothing."""
        radarr = self.kind == "radarr"
        naming = await self._call("GET", "/config/naming")
        if not (naming.get("renameMovies" if radarr else "renameEpisodes")):         # off by default: it would silently rename nothing
            raise ArrError(f"{self._name} tiene desactivado «Renombrar {'películas' if radarr else 'episodios'}» (Ajustes → Gestión de medios): sin eso no renombra nada")
        files_path, id_param, file_key = ("/moviefile", "movieId", "movieFileId") if radarr else ("/episodefile", "seriesId", "episodeFileId")
        await self._until(lambda: self._call("GET", files_path, params={id_param: item_id}), what=f"{self._name} no ha reconocido el archivo")
        proposals = await self._call("GET", "/rename", params={id_param: item_id}) or []
        if proposals:
            await self._run({"name": "RenameFiles", id_param: item_id, "files": [p[file_key] for p in proposals if file_key in p]})
        # where each file went comes from the proposal itself (paths relative to the title's folder): listing the files again right after the
        # command can still show the old and the new record together
        moves = [{"from": str(p["existingPath"]), "to": str(p["newPath"])} for p in proposals if p.get("existingPath") and p.get("newPath")]
        return {"moves": moves, "renamed": len(proposals)}

    # -- reading the library -------------------------------------------------------------------------------------------------

    async def movies(self) -> list[dict]:
        """Every movie of the library with the file it has, if any (Radarr)."""
        return list(await self._call("GET", "/movie") or [])

    async def all_series(self) -> list[dict]:
        """Every series of the library with its per-season file counts (Sonarr)."""
        return list(await self._call("GET", "/series") or [])

    async def episode_files(self, series_id: int) -> list[dict]:
        return list(await self._call("GET", "/episodefile", params={"seriesId": series_id}) or [])

    # -- importing into the library -----------------------------------------------------------------------------------------

    async def library_folders(self) -> list[str]:
        folders = await self._call("GET", "/rootfolder")
        return [str(f["path"]) for f in folders if f.get("path")]

    async def naming_enabled(self) -> bool:
        naming = await self._call("GET", "/config/naming")
        return bool(naming.get("renameMovies" if self.kind == "radarr" else "renameEpisodes"))

    async def require_naming(self) -> None:
        radarr = self.kind == "radarr"
        if not await self.naming_enabled():
            raise ArrError(f"{self._name} tiene desactivado «Renombrar {'películas' if radarr else 'episodios'}» (Ajustes → Gestión de medios): sin eso no renombra nada")

    async def _candidate(self, source: str) -> dict:
        """What the program makes of the file (quality, language, group...). Asked by folder only: asking for a title whose own
        folder does not exist yet makes it fail."""
        folder = posixpath.dirname(source.replace("\\", "/"))
        found = await self._call("GET", "/manualimport", params={"folder": folder})
        mine = [c for c in found or [] if str(c.get("path", "")).replace("\\", "/") == source.replace("\\", "/")]
        if not mine:
            raise ArrError(f"{self._name} no ve el archivo en {folder}: ¿comparte esa carpeta con AutoUploadrr en la misma ruta?")
        return mine[0]

    async def _quality(self, quality: dict | None, resolution: int | None) -> dict:
        if not quality:  # the program could not guess one (no quality in the name): derive it from the real resolution
            defs = [d.get("quality") or {} for d in await self._call("GET", "/qualitydefinition") or []]
            same = [q for q in defs if resolution and q.get("resolution") == resolution and q.get("modifier", "none") == "none"]
            pick = next((q for q in same if q.get("source") == "web"), same[0] if same else None)
            if not pick:
                raise ArrError(f"{self._name} no pudo deducir la calidad del archivo y no hay una definición para {resolution or '?'}p")
            return {"quality": pick, "revision": {"version": 1, "real": 0, "isRepack": False}}
        """The quality the program guessed, corrected to the file's real resolution when it guessed lower (a name without quality, or an AV1
        file its MediaInfo cannot read, can land on 720p for a 1080p file). Same source, so WEB-DL stays WEB-DL."""
        have = (quality.get("quality") or {})
        if not resolution or not have or int(have.get("resolution") or 0) >= resolution:
            return quality
        for d in await self._call("GET", "/qualitydefinition") or []:
            q = d.get("quality") or {}
            if q.get("source") == have.get("source") and q.get("resolution") == resolution and q.get("modifier", "none") == have.get("modifier", "none"):
                return {**quality, "quality": q}
        return quality

    async def import_movie(self, movie_id: int, source: str, resolution: int | None = None) -> str:
        """Move the file into the movie's library folder, named by Radarr's formats. Returns its new path (as Radarr sees it)."""
        movie = await self._call("GET", f"/movie/{movie_id}")
        if movie.get("hasFile"):
            raise ArrError("Radarr ya tiene un archivo de esta película; no lo sobrescribo")
        c = await self._candidate(source)
        file = {"path": c["path"], "movieId": movie_id, "quality": await self._quality(c.get("quality"), resolution), "languages": c.get("languages") or [],
                "releaseGroup": self._cfg.release_group or c.get("releaseGroup") or "", "indexerFlags": c.get("indexerFlags", 0)}
        await self._run({"name": "ManualImport", "importMode": "move", "files": [file]})
        files = await self._call("GET", "/moviefile", params={"movieId": movie_id})
        if not files:
            raise ArrError("Radarr no ha importado el archivo")
        return str(max(files, key=lambda f: f.get("id", 0))["path"])

    async def import_episode(self, series_id: int, source: str, season: int | None, episode: int | None, resolution: int | None = None) -> str:
        """The same for one episode of a series: Sonarr puts it in the series folder, in its season folder."""
        c = await self._candidate(source)
        ids = [e["id"] for e in c.get("episodes") or [] if (c.get("series") or {}).get("id") == series_id]
        if not ids and season is not None and episode is not None:        # it matched another title by the file name: find the episode ourselves
            episodes = await self._call("GET", "/episode", params={"seriesId": series_id})
            ids = [e["id"] for e in episodes if e.get("seasonNumber") == season and e.get("episodeNumber") == episode]
        if not ids:
            raise ArrError("Sonarr no sabe a qué episodio corresponde el archivo")
        taken = [e for e in await self._call("GET", "/episode", params={"seriesId": series_id}) if e["id"] in ids and e.get("hasFile")]
        if taken:
            raise ArrError("Sonarr ya tiene un archivo de este episodio; no lo sobrescribo")
        file = {"path": c["path"], "seriesId": series_id, "episodeIds": ids, "quality": await self._quality(c.get("quality"), resolution), "languages": c.get("languages") or [],
                "releaseGroup": self._cfg.release_group or c.get("releaseGroup") or "", "indexerFlags": c.get("indexerFlags", 0), "releaseType": c.get("releaseType") or "singleEpisode"}
        await self._run({"name": "ManualImport", "importMode": "move", "files": [file]})
        files = await self._call("GET", "/episodefile", params={"seriesId": series_id})
        if not files:
            raise ArrError("Sonarr no ha importado el archivo")
        return str(max(files, key=lambda f: f.get("id", 0))["path"])

    async def unregister(self, item_id: int) -> None:
        """Remove a title this app added by mistake from the program. Its files are never deleted."""
        if self.kind == "radarr":
            await self._call("DELETE", f"/movie/{item_id}", params={"deleteFiles": "false", "addImportExclusion": "false"}, ok=(200, 204))
        else:
            await self._call("DELETE", f"/series/{item_id}", params={"deleteFiles": "false", "addImportListExclusion": "false"}, ok=(200, 204))

    async def _command(self, body: dict) -> int | None:
        started = await self._call("POST", "/command", json=body, ok=(200, 201))
        return started.get("id") if isinstance(started, dict) else None

    async def _run(self, body: dict, *, tries: int = 3) -> None:
        """Start a command and wait for it. Right after a title is added the program is still busy with its own refresh and a command can fail
        on the first try and work on the next, so a failed one is started again a few times before giving up."""
        for attempt in range(tries):
            try:
                return await self._wait_for(await self._command(body))
            except _CommandFailed as exc:
                if attempt == tries - 1:
                    raise ArrError(str(exc)) from None
                await asyncio.sleep(self._poll * (attempt + 1))

    async def _wait_for(self, command_id: int | None) -> None:
        """Commands run in the background; the next step needs this one finished."""
        if command_id is None:
            return

        waited = 0.0
        while waited <= self._limit:
            found = await self._call("GET", f"/command/{command_id}")
            current = str(found.get("status") or "")
            if current == "completed":
                return
            if current in {"failed", "aborted", "cancelled", "orphaned"}:
                why = str(found.get("message") or found.get("exception") or "").strip()[:200]
                raise _CommandFailed(f"{self._name} no pudo terminar la tarea «{found.get('name') or '?'}» ({current}{': ' + why if why else ''})")
            await asyncio.sleep(self._poll)
            waited += self._poll
        raise ArrError(f"{self._name} tarda demasiado en terminar la tarea")

    async def _until(self, probe, *, what: str) -> None:
        """Wait for something to show up (a rescan is not instant)."""
        waited = 0.0
        while waited <= self._limit:
            if await probe():
                return
            await asyncio.sleep(self._poll)
            waited += self._poll
        raise ArrError(what)

    async def _language_profile(self) -> int | None:
        """Sonarr v3 wants a language profile; v4 dropped them (the endpoint is gone or empty)."""
        try:
            profiles = await self._call("GET", "/languageprofile")
        except ArrError:
            return None
        return int(profiles[0]["id"]) if isinstance(profiles, list) and profiles and "id" in profiles[0] else None


def folder_of(path: str, is_dir: bool) -> str:
    """The folder a program should look at: the folder itself, or the one holding a single file."""
    path = path.replace("\\", "/").rstrip("/")
    return path if is_dir else posixpath.dirname(path)


def _series_link(base: str, series: dict) -> str:
    slug = series.get("titleSlug")
    return f"{base}/series/{slug}" if slug else base


def _reason(resp: httpx.Response) -> str:
    """What the program says went wrong (its validation errors are a list of {errorMessage}); never more than a short sentence."""
    try:
        body = resp.json()
    except ValueError:
        return "sin detalle"
    if isinstance(body, list):
        text = "; ".join(str(i.get("errorMessage")) for i in body if isinstance(i, dict) and i.get("errorMessage"))
    elif isinstance(body, dict):
        text = str(body.get("message") or body.get("errorMessage") or "")
    else:
        text = ""
    return text[:200] or "sin detalle"
