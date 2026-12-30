"""Telling Radarr or Sonarr about the title of a job whose files AutoUploadrr has already prepared."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from app import jobs
from app.arr import ArrClient, ArrError, Kind, folder_of, to_their_path
from app.pathmaps import translate

__all__ = ["ArrError", "add_job", "add_pack", "rename_files", "rename_job"]
from app.settings_store import load_settings
from app.uploader.mediainfo import VIDEO_EXTENSIONS, list_videos, mediainfo_text, representative_video, stream_summary
from app.uploader.naming import episodes_in, resolution_label
from app.uploader.tmdb import TmdbClient, TmdbError


async def _series_tvdb(settings, tmdb_id: int) -> int:
    """The TVDB id Sonarr needs: TMDb lists it for most series; when it does not, Sonarr is asked, which knows it from its own metadata
    (by the TMDb id, then the IMDb one), so no TheTVDB key is needed."""
    if not settings.tmdb_api_key:
        raise ArrError("Configura primero la clave de TMDb en Ajustes")
    tmdb = TmdbClient(settings.tmdb_api_key)
    try:
        tvdb = await tmdb.tvdb_id(tmdb_id)
        if tvdb is None and settings.sonarr is not None and settings.sonarr.ready:
            sonarr = ArrClient("sonarr", settings.sonarr)
            try:
                tvdb = await sonarr.lookup_tvdb(f"tmdb:{tmdb_id}")
                if tvdb is None and (imdb := await tmdb.imdb_of_series(tmdb_id)):
                    tvdb = await sonarr.lookup_tvdb(f"imdb:tt{imdb:07d}")
            finally:
                await sonarr.aclose()
    except TmdbError as exc:
        raise ArrError(str(exc)) from None
    finally:
        await tmdb.aclose()
    if tvdb is None:
        raise ArrError("TMDb no tiene el id de TVDB de esa serie, así que Sonarr no puede añadirla")
    return tvdb


class _Target:
    """What is needed to talk to Radarr/Sonarr about a job's files."""

    def __init__(self, job, kind: Kind, config, tmdb_id: int, tvdb: int | None, path: Path, folder: str, title: str):
        self.job, self.kind, self.config, self.tmdb_id, self.tvdb, self.path, self.folder, self.title = job, kind, config, tmdb_id, tvdb, path, folder, title

    @property
    def is_movie(self) -> bool:
        return self.kind == "radarr"


async def _target(job_id: int) -> _Target:
    job = jobs.get_job(job_id)
    if job is None:
        raise ArrError("No existe ese trabajo")
    if not job.output_path or not job.release:
        raise ArrError("El trabajo aún no ha preparado nada")
    meta = job.release.get("meta") or {}
    tmdb_id = meta.get("tmdb_id")
    if not tmdb_id:
        raise ArrError("Sin ID de TMDb: elige la ficha en la revisión primero")
    settings = load_settings()
    is_movie = meta.get("kind") == "movie"
    kind: Kind = "radarr" if is_movie else "sonarr"
    config = settings.radarr if is_movie else settings.sonarr
    if config is None or not config.ready:
        raise ArrError(f"{kind.capitalize()} no está configurado en Ajustes")
    path = Path(job.output_path)
    if not path.exists():
        raise ArrError("Los archivos ya no están en su carpeta")
    folder = to_their_path(folder_of(str(path), path.is_dir()), settings.hook_path_maps)
    tvdb = None if is_movie else await _series_tvdb(settings, int(tmdb_id))     # Sonarr knows series by their TVDB id
    return _Target(job, kind, config, int(tmdb_id), tvdb, path, folder, str(meta.get("title") or ""))


async def _register(client: ArrClient, target: _Target) -> dict:
    if target.is_movie:
        return await client.add_movie(target.tmdb_id, target.folder)
    return await client.add_series(target.tvdb or 0, target.folder, season_folder=target.path.is_dir())


async def add_pack(job_id: int) -> dict:
    """The movies of a pack that stays where it is: each one that has a folder of its own is added to Radarr pointing at it, unmonitored and
    without searching. A loose file cannot be (Radarr wants a folder for each movie): it is said in the log, and "move to the library" in the
    settings is what gives each one its own folder."""
    job = jobs.get_job(job_id)
    config = load_settings().radarr
    if job is None or not job.release or config is None or not config.ready:
        raise ArrError("Radarr no está configurado en Ajustes")
    release = job.release
    root = Path(str(release.get("path") or job.output_path or ""))
    maps = load_settings().hook_path_maps
    client = ArrClient("radarr", config)
    added = skipped = 0
    try:
        for item in (release.get("meta") or {}).get("pack_items") or []:
            tmdb_id, path = item.get("tmdb_id"), root / str(item.get("path") or "")
            label = item.get("title") or path.name
            if not tmdb_id:
                continue
            if not path.is_dir():
                skipped += 1
                jobs.add_event(job_id, f"Radarr: «{label}» es un archivo suelto y no tiene carpeta propia; no se añade (usa «mover a la biblioteca» en Ajustes → Radarr)", level="warn", stage="arr")
                continue
            try:
                result = await client.add_movie(int(tmdb_id), to_their_path(str(path), maps))
            except ArrError as exc:
                jobs.add_event(job_id, f"Radarr: no se pudo añadir «{label}»: {exc}", level="warn", stage="arr")
                continue
            added += result["status"] == "added"
            jobs.add_event(job_id, f"Añadida a Radarr: {label}" if result["status"] == "added" else f"Ya estaba en Radarr: {label}", stage="arr")
    finally:
        await client.aclose()
    return {"status": "added", "added": added, "skipped": skipped, "program": "radarr", "link": config.url}


async def add_job(job_id: int) -> dict:
    """Add the job's title to Radarr (movies) or Sonarr (series), pointing at the folder of its files, unmonitored and without searching.
    Raises ArrError with a message fit for the person when it cannot be done."""
    current = jobs.get_job(job_id)
    if current is not None and ((current.release or {}).get("meta") or {}).get("is_pack"):
        return await add_pack(job_id)
    target = await _target(job_id)
    client = ArrClient(target.kind, target.config)
    try:
        result = await _register(client, target)
    finally:
        await client.aclose()
    name = target.kind.capitalize()
    if result["status"] == "added" and result.get("id"):
        jobs.update_job(job_id, arr_ref=f"{target.kind}:{target.tmdb_id}:{result['id']}")
    jobs.add_event(job_id, f"Añadida a {name}: {result.get('title') or target.title}" if result["status"] == "added"
                   else f"Ya estaba en {name}: no se ha tocado", stage="arr")
    return {**result, "program": target.kind}


def _same_folder(a: str, b: str) -> bool:
    return a.replace("\\", "/").rstrip("/").lower() == b.replace("\\", "/").rstrip("/").lower()


def _locate(path: Path) -> Path:
    """The job's file, even if the program already renamed it and the job still has the old name (a rename that was cut short): when the
    folder holds exactly one video, that is the one."""
    if path.exists():
        return path
    if path.parent.is_dir():
        videos = [p for p in path.parent.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS]
        if len(videos) == 1:
            return videos[0]
    return path


def _resolution(video: Path) -> int | None:
    """The real resolution of the file (1080 for 1080p, cinemascope crops included), None when it cannot be read."""
    try:
        summary = stream_summary(video)
        label = resolution_label(summary.get("width"), summary.get("height"))     # type: ignore[arg-type]
        return int(label[:-1]) if label else None
    except Exception:
        return None


async def _import_pack(client: ArrClient, job_id: int, series_id: int, folder: Path, maps, root: Path) -> Path:
    """Every episode of a folder goes into the series' library one at a time (a pack is not one import). One that fails does not stop the rest, and
    the failures are reported together; what already went in has left the folder, so a retry only sees what is left."""
    imported: list[Path] = []
    failures: list[str] = []
    for video in list_videos(folder):
        found = episodes_in([video.name])
        season, episode = found[0] if found else (None, None)
        try:
            moved = Path(translate(await client.import_episode(series_id, to_their_path(str(video), maps), season, episode, _resolution(video)), maps))
        except ArrError as exc:
            failures.append(f"{video.name}: {exc}")
            continue
        if not moved.is_file():
            failures.append(f"{video.name}: el archivo importado no está donde Sonarr dice ({moved.name})")
            continue
        try:                                               # the program may have copied instead of moved
            if video.is_file() and video.stat().st_size == moved.stat().st_size and not video.samefile(moved):
                video.unlink()
        except OSError:
            pass
        imported.append(moved)
        jobs.add_event(job_id, f"Movido a la biblioteca de Sonarr: {video.name} → {moved.name}", stage="arr")
    if failures:
        done = f"Importados {len(imported)}; " if imported else ""
        raise ArrError(f"{done}no se pudo importar: " + " | ".join(failures))
    if not imported:
        raise ArrError("No hay episodios que importar en la carpeta")
    parents = {m.parent for m in imported}
    content = parents.pop() if len(parents) == 1 else Path(os.path.commonpath([str(m.parent) for m in imported]))
    if len(list_videos(content)) > len(imported):
        jobs.add_event(job_id, "Sonarr: la carpeta de la biblioteca tiene más episodios que los importados ahora; la subida los incluirá", level="warn", stage="arr")
    jobs.update_job(job_id, output_path=str(content))
    jobs.add_event(job_id, f"Importada la carpeta a Sonarr: {len(imported)} episodio(s) en {content.relative_to(root) if content.is_relative_to(root) else content}", stage="arr")
    return content


async def rename_files(job_id: int, *, is_movie: bool, tmdb_id: int, title: str, path: Path, season: int | None = None, episode: int | None = None,
                       track: bool = True) -> Path | None:
    """Before preparing: register the title in Radarr/Sonarr, let them rename the files, and say what the content is called now.

    Returns None when nothing applies (the program is not set up for it, or it is a dry run), otherwise the path of the content: the renamed
    file, or the same path when it is a folder or was already well named. Raises ArrError when it cannot be done, and then nothing is uploaded.
    The files are never moved out of their folder and the title is registered unmonitored, without searching.
    `track=False` is for one movie of a pack: the job keeps pointing at the pack, not at this movie."""
    settings = load_settings()
    kind: Kind = "radarr" if is_movie else "sonarr"
    config = settings.radarr if is_movie else settings.sonarr
    if config is None or not config.ready or not config.rename_before_upload:
        return None
    job = jobs.get_job(job_id)
    if job is None:
        raise ArrError("No existe ese trabajo")
    name = kind.capitalize()
    if job.dry_run:
        jobs.add_event(job_id, f"Prueba (dry-run): no se renombra con {name}", stage="arr")
        return None
    path = _locate(path)
    if not path.exists():
        raise ArrError("Los archivos ya no están en su carpeta")
    was_file = path.is_file()                              # asked now: once the program renames it, the old path is gone
    move = bool(config.move_to_library and config.root_folder)
    pack = move and not was_file and not is_movie          # a folder of episodes: Sonarr takes them into the library one by one
    if move and not was_file and is_movie:                 # a movie folder would take its extras along: renamed where it is instead
        jobs.add_event(job_id, f"{name}: la carpeta no se mueve a la biblioteca (solo un archivo suelto); se renombra donde está", level="warn", stage="arr")
        move = False
    folder = to_their_path(folder_of(str(path), path.is_dir()), settings.hook_path_maps)
    source_theirs = to_their_path(str(path), settings.hook_path_maps)
    tvdb = None if is_movie else await _series_tvdb(settings, tmdb_id)         # Sonarr knows series by their TVDB id
    client = ArrClient(kind, config)
    try:
        previous = (job.arr_ref or "").split(":") if track else []
        if len(previous) == 3 and previous[0] == kind and previous[1] != str(tmdb_id):     # the match was corrected: take the wrong title out
            await client.unregister(int(previous[2]))
            jobs.update_job(job_id, arr_ref=None)
            jobs.add_event(job_id, f"Quitada de {name} la ficha anterior (la de TMDb {previous[1]})", stage="arr")
        where = None if move else folder
        added = await (client.add_movie(tmdb_id, where) if is_movie else client.add_series(tvdb or 0, where, season_folder=move or not was_file))
        if added["status"] == "exists" and not move and not _same_folder(str(added.get("path") or ""), folder):
            raise ArrError(f"{name} ya tiene este título en otra carpeta ({added.get('path') or '?'}): no puede renombrar estos archivos")
        if not added.get("id"):
            raise ArrError(f"{name} no devolvió el título que acaba de añadir")
        if track:
            jobs.update_job(job_id, arr_ref=f"{kind}:{tmdb_id}:{added['id']}")
        if pack:
            await client.require_naming()
            return await _import_pack(client, job_id, int(added["id"]), path, settings.hook_path_maps, Path(config.root_folder))
        if move:                                           # the program takes the file into its library, named by its formats
            await client.require_naming()
            imported = await (client.import_movie(int(added["id"]), source_theirs, _resolution(path)) if is_movie
                              else client.import_episode(int(added["id"]), source_theirs, season, episode, _resolution(path)))
            moved = Path(translate(imported, settings.hook_path_maps))
            if not moved.is_file():
                raise ArrError(f"El archivo importado no está donde {name} dice ({moved.name})")
            if track:
                jobs.update_job(job_id, output_path=str(moved))
            try:                                           # the program may have copied instead of moved (hardlink/copy settings, another mount)
                if was_file and path.is_file() and path.stat().st_size == moved.stat().st_size and not path.samefile(moved):
                    path.unlink()                          # the same file is in the library now: it is not kept twice
            except OSError:
                pass
            jobs.add_event(job_id, f"Movido a la biblioteca de {name}: {path.name} → {moved.relative_to(Path(config.root_folder)) if moved.is_relative_to(Path(config.root_folder)) else moved}", stage="arr")
            return moved
        outcome = await client.rename(int(added["id"]))
    finally:
        await client.aclose()
    new_path = path
    if was_file and outcome["moves"]:
        mine = [m for m in outcome["moves"] if Path(m["from"]).name == path.name] or outcome["moves"][:1]
        new_path = path.parent / Path(mine[0]["to"]).name
        if not new_path.is_file():
            raise ArrError(f"El archivo renombrado no está donde {name} dice ({new_path.name})")
    if track and new_path != job.output_path and str(new_path) != job.output_path:
        jobs.update_job(job_id, output_path=str(new_path))
    jobs.add_event(job_id, (f"Renombrado con {name}: {path.name} → {new_path.name}" if new_path != path
                            else f"Renombrado con {name}: {outcome['renamed']} archivo(s) dentro de la carpeta" if outcome["renamed"]
                            else f"{name}: los archivos ya estaban bien nombrados"), stage="arr")
    return new_path


async def rename_job(job_id: int) -> dict:
    """The same step for a job that is already prepared (the release exists): used right before the upload when the title was not known at the
    preparation (no TMDb match then, fixed in the review) or was corrected. It refreshes the release's path and its MediaInfo text, which names the file."""
    job = jobs.get_job(job_id)
    if job is None or not job.output_path or not job.release:
        raise ArrError("El trabajo aún no ha preparado nada")
    meta = job.release.get("meta") or {}
    tmdb_id = meta.get("tmdb_id")
    if not tmdb_id:
        raise ArrError("Sin ID de TMDb: elige la ficha en la revisión primero")
    is_movie = meta.get("kind") == "movie"
    kind = "radarr" if is_movie else "sonarr"
    if (job.arr_ref or "").startswith(f"{kind}:{tmdb_id}:"):
        return {"renamed": 0, "path": job.output_path, "program": kind, "skipped": True}        # already done for this very title
    old = Path(job.output_path)
    new = await rename_files(job_id, is_movie=is_movie, tmdb_id=int(tmdb_id), title=str(meta.get("title") or ""), path=old,
                             season=meta.get("season"), episode=meta.get("episode"))
    if new is None:
        return {"renamed": 0, "path": job.output_path, "program": kind, "skipped": True}
    release = dict((jobs.get_job(job_id) or job).release or job.release)
    release["path"] = str(new)
    video = await asyncio.to_thread(representative_video, new)
    release["mediainfo_text"] = await asyncio.to_thread(mediainfo_text, video)
    jobs.update_job(job_id, release=release)
    return {"renamed": 1, "path": str(new), "program": kind}
