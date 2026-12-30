"""The review step of a job: pick the TMDb match, edit the metadata and the description, take new screenshots, preview what each
tracker would receive and look for duplicates. Split from `jobs.py`; the routes still live under /api/jobs."""

from __future__ import annotations

import asyncio
import glob
import random
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app import igdb_memory
from app import jobs as jobs_db
from app.api.deps import current_user
from app.api.jobs import PreviewBody, merged_overrides, owned_job
from app.api.limits import limited
from app.config import get_settings
from app.orm import Job, JobStatus, User
from app.settings_store import load_settings
from app.uploader import collection
from app.uploader.description import base_description, default_description
from app.uploader.games import PLATFORMS, clean_title
from app.uploader.igdb import IgdbClient, IgdbError, apply_game, screenshot_urls
from app.uploader.imagehost import FallbackHost, ImageHostError, build_image_host
from app.uploader.mediainfo import representative_video
from app.uploader.models import MediaKind, Release
from app.uploader.naming import build_release_name
from app.uploader.screenshots import BadTime, ScreenshotError, parse_times, take_screenshots
from app.uploader.tmdb import TmdbClient, TmdbError, TmdbNotFound
from app.uploader.trackers.unit3d import Unit3dTracker, describe_for, payload_preview, pick_signature

router = APIRouter(prefix="/api/jobs", tags=["review"])


class TmdbBody(BaseModel):
    tmdb_id: int = Field(gt=0)
    kind: Literal["movie", "tv"]


@router.post("/{job_id}/tmdb")
async def set_tmdb(job_id: int, body: TmdbBody, user: User = Depends(current_user)) -> dict:
    """Pick the TMDb title by hand during review; refreshes title, year, ids, synopsis and poster."""
    job = owned_job(job_id, user)
    if job.status != JobStatus.AWAITING_REVIEW.value or not job.release:
        raise HTTPException(status.HTTP_409_CONFLICT, "El trabajo no está esperando revisión")
    api_key = load_settings().tmdb_api_key
    if not api_key:
        raise HTTPException(status.HTTP_409_CONFLICT, "Configura primero la clave de TMDb en Ajustes")

    release = Release.model_validate(job.release)
    if release.meta.is_pack:
        raise HTTPException(status.HTTP_409_CONFLICT, "Un pack de películas no tiene una ficha de TMDb: cada película se identifica por separado")
    client = TmdbClient(api_key)
    try:
        meta = await client.by_id(release.meta, MediaKind(body.kind), body.tmdb_id)
    except TmdbNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"TMDb no tiene ninguna {'película' if body.kind == 'movie' else 'serie'} con el id {body.tmdb_id}") from exc
    except TmdbError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()

    release.meta = meta
    release.name = build_release_name(meta)
    jobs_db.update_job(job_id, release=release.model_dump(mode="json"))
    jobs_db.add_event(job_id, f"TMDb elegido a mano: {body.kind} {body.tmdb_id} ({meta.title})", stage="review")
    return jobs_db.job_dict(job_id)


class IgdbBody(BaseModel):
    igdb_id: int = Field(gt=0)


@router.post("/{job_id}/igdb")
async def set_igdb(job_id: int, body: IgdbBody, user: User = Depends(current_user)) -> dict:
    """Pick the IGDB game by hand during review (games only); refreshes title, year, ids, synopsis, cover and trailer."""
    job = owned_job(job_id, user)
    if job.status != JobStatus.AWAITING_REVIEW.value or not job.release:
        raise HTTPException(status.HTTP_409_CONFLICT, "El trabajo no está esperando revisión")
    cfg = load_settings()
    if not (cfg.igdb_client_id and cfg.igdb_client_secret):
        raise HTTPException(status.HTTP_409_CONFLICT, "Configura primero las credenciales de IGDB en Ajustes")
    release = Release.model_validate(job.release)
    if release.meta.kind is not MediaKind.GAME or release.meta.is_pack:
        raise HTTPException(status.HTTP_409_CONFLICT, "Este release no es un juego" if not release.meta.is_pack else "Un pack de juegos no tiene una ficha de IGDB")
    client = IgdbClient(cfg.igdb_client_id, cfg.igdb_client_secret)
    try:
        game = await client.by_id(body.igdb_id)
    except IgdbError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()
    if game is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"IGDB no tiene ningún juego con el id {body.igdb_id}")
    release.meta = apply_game(release.meta, game)
    release.name = build_release_name(release.meta)
    igdb_memory.remember(release.meta.platform_key, clean_title(release.path.name)[0], body.igdb_id)      # the same title is not guessed again
    jobs_db.update_job(job_id, release=release.model_dump(mode="json"))
    jobs_db.add_event(job_id, f"IGDB elegido a mano: {body.igdb_id} ({release.meta.title})", stage="review")
    return jobs_db.job_dict(job_id)


def _draft_release(job: Job, body: PreviewBody) -> Release:
    """The prepared release with the user's unsaved name/description edits applied."""
    if not job.release:
        raise HTTPException(status.HTTP_409_CONFLICT, "El release aún no está preparado")
    data = dict(job.release)
    if body.name:
        data["name"] = body.name
    if body.description is not None:
        data["description"] = body.description
    if body.descriptions is not None:
        data["description_overrides"] = merged_overrides(data.get("description_overrides") or {}, body.descriptions, job.trackers)
    return Release.model_validate(data)


def _job_trackers(job: Job) -> list:
    settings = load_settings()
    return [cfg for name in job.trackers if (cfg := settings.effective_tracker(name))]


def _pending_trackers(job: Job) -> list:
    """The trackers this review is about. When more trackers are added to a finished job, only those: the ones where it already went up
    (or failed) are left out, as checking them would only find the job's own upload as a "duplicate". Otherwise, those not uploaded yet."""
    configs = _job_trackers(job)
    if job.adding:
        return [cfg for cfg in configs if cfg.name in job.adding] or configs
    done = {r["tracker"] for r in job.results or [] if r.get("ok")}
    return [cfg for cfg in configs if cfg.name not in done] or configs


def _reason(exc: Exception) -> str:
    """Why a tracker could not be asked, in words the person can act on."""
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code in (401, 403):
            return f"el tracker rechazó la consulta (HTTP {code}): revisa la API key o si bloquea la IP del servidor"
        if code == 429:
            return "el tracker limita las consultas (HTTP 429): prueba de nuevo en un rato"
        return f"el tracker respondió con un error (HTTP {code})"
    if isinstance(exc, httpx.TimeoutException):
        return "el tracker no respondió a tiempo"
    if isinstance(exc, httpx.TransportError):
        return "no se pudo conectar con el tracker"
    return f"{type(exc).__name__}: {exc}"


SOURCE_CHOICES = ["WEB-DL", "WEBRip", "BluRay", "UHD BluRay", "HDTV", "DVD"]


class MetaBody(BaseModel):
    release_type: str | None = Field(default=None, max_length=20)  # what the tracker files it under; "" clears it
    source: str | None = Field(default=None, max_length=20)        # where it comes from, used in the name; "" clears it
    resolution: str | None = Field(default=None, max_length=10)    # "" clears it
    platform_key: str | None = Field(default=None, max_length=12)  # a game's platform: what the tracker files it under


@router.post("/{job_id}/payload")
def preview_payload(job_id: int, body: PreviewBody, user: User = Depends(current_user)) -> dict:
    """Everything that would be sent to each tracker, and what would make it fail. Sends nothing."""
    job = owned_job(job_id, user)
    release = _draft_release(job, body)
    configs = _pending_trackers(job)
    return {
        "trackers": [payload_preview(cfg, release, job.anonymous) for cfg in configs],
        "options": {
            # a game is filed by its platform: the choices are the platforms the trackers have a type id for
            "types": sorted({k for cfg in configs for k in cfg.game_type_ids if k != "Game"}) if release.meta.kind is MediaKind.GAME
            else sorted({k for cfg in configs for k in cfg.type_ids}),
            "sources": SOURCE_CHOICES,
            "resolutions": sorted({k for cfg in configs for k in cfg.resolution_ids}),
        },
    }


@router.put("/{job_id}/meta")
def set_meta(job_id: int, body: MetaBody, user: User = Depends(current_user)) -> dict:
    """Fix the type, source or resolution during review; the release name is rebuilt."""
    job = owned_job(job_id, user)
    if job.status != JobStatus.AWAITING_REVIEW.value or not job.release:
        raise HTTPException(status.HTTP_409_CONFLICT, "El trabajo no está esperando revisión")
    configs = _job_trackers(job)
    type_keys = {k for cfg in configs for k in cfg.type_ids}
    allowed = {
        "release_type": type_keys,
        "source": set(SOURCE_CHOICES) | type_keys,   # a tracker map written before types were split still has "BluRay"
        "resolution": {k for cfg in configs for k in cfg.resolution_ids},
    }
    release = Release.model_validate(job.release)
    update: dict = {}
    if release.meta.kind is MediaKind.GAME:
        known = {k for cfg in configs for k in cfg.game_type_ids}
        if body.platform_key is not None:
            if body.platform_key not in known or body.platform_key not in PLATFORMS:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{body.platform_key!r} no es una plataforma conocida en estos trackers")
            update = {"platform_key": body.platform_key, "platform": PLATFORMS[body.platform_key][0]}
        release.meta = release.meta.model_copy(update=update)
        release.name = build_release_name(release.meta)
        jobs_db.update_job(job_id, release=release.model_dump(mode="json"))
        jobs_db.add_event(job_id, f"Plataforma cambiada a mano: {update.get('platform_key')}", stage="review")
        return jobs_db.job_dict(job_id)
    for field in ("release_type", "source", "resolution"):
        value = getattr(body, field)
        if value is None:
            continue
        if value and value not in allowed[field]:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{value!r} no es un valor conocido de «{field}» en estos trackers")
        update[field] = value or None
    release.meta = release.meta.model_copy(update=update)
    release.name = build_release_name(release.meta)
    jobs_db.update_job(job_id, release=release.model_dump(mode="json"))
    jobs_db.add_event(job_id, f"Detalles cambiados a mano: {update}", stage="review")
    return jobs_db.job_dict(job_id)


class PackBody(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)    # the pack's own title; the release name is rebuilt from it
    overview: str | None = Field(default=None, max_length=4000)              # what it is, in the person's words; "" clears it


@router.put("/{job_id}/pack")
def set_pack(job_id: int, body: PackBody, user: User = Depends(current_user)) -> dict:
    """The title and the text of a pack of movies or games (the list of what it contains is built from the files)."""
    job = owned_job(job_id, user)
    if job.status != JobStatus.AWAITING_REVIEW.value or not job.release:
        raise HTTPException(status.HTTP_409_CONFLICT, "El trabajo no está esperando revisión")
    release = Release.model_validate(job.release)
    if not release.meta.is_pack:
        raise HTTPException(status.HTTP_409_CONFLICT, "Este release no es un pack")
    update: dict = {}
    if body.title is not None:
        update["title"] = body.title.strip()
    if body.overview is not None:
        update["overview"] = body.overview.strip() or None
    release.meta = release.meta.model_copy(update=update)
    release.name = build_release_name(release.meta)
    jobs_db.update_job(job_id, release=release.model_dump(mode="json"))
    jobs_db.add_event(job_id, f"Pack: título «{release.meta.title}»" + (" y descripción cambiados a mano" if body.overview is not None else " cambiado a mano"), stage="review")
    return jobs_db.job_dict(job_id)


class NewShots(BaseModel):
    count: int = Field(default=4, ge=1, le=12)
    times: str | None = Field(default=None, max_length=200)  # "1:23, 45:10": exact instants instead of spread-out frames


class KeepShots(BaseModel):
    urls: list[str] = Field(max_length=12)


def _review_release(job: Job) -> Release:
    if job.status != JobStatus.AWAITING_REVIEW.value or not job.release:
        raise HTTPException(status.HTTP_409_CONFLICT, "El trabajo no está esperando revisión")
    return Release.model_validate(job.release)


async def _igdb_shots(job: Job, release: Release, count: int, host: FallbackHost, cfg) -> list[str]:
    """A fresh pick of the game's IGDB screenshots, uploaded to the image host (a game has no video to capture)."""
    if not release.meta.igdb_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Elige primero el juego en IGDB")
    client = IgdbClient(cfg.igdb_client_id, cfg.igdb_client_secret)
    try:
        game = await client.by_id(release.meta.igdb_id)
    except IgdbError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()
    found = screenshot_urls(game or {}, 50)
    if not found:
        raise HTTPException(status.HTTP_409_CONFLICT, "IGDB no tiene imágenes de este juego")
    picked = random.sample(found, min(count, len(found)))
    folder = get_settings().data_dir / "work" / jobs_db.job_tag(job) / "igdb"
    folder.mkdir(parents=True, exist_ok=True)
    out: list[str] = []
    try:
        async with httpx.AsyncClient(timeout=30) as http:
            for n, url in enumerate(picked, 1):
                resp = await http.get(url)
                resp.raise_for_status()
                path = folder / f"img-{n:02d}.jpg"
                path.write_bytes(resp.content)
                out.append(await host.upload(path))
    except (httpx.HTTPError, ImageHostError, OSError) as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"{type(exc).__name__}: {exc}") from exc
    return out


async def _pack_shots(job: Job, release: Release, count: int, host: FallbackHost, cfg) -> list[str]:
    """A fresh set of pictures for a pack: frames of movies spread through it, or IGDB images of its games."""
    folder = get_settings().data_dir / "work" / jobs_db.job_tag(job) / ("igdb" if release.meta.kind is MediaKind.GAME else "screens")
    if release.meta.kind is MediaKind.GAME:
        if not (cfg.igdb_client_id and cfg.igdb_client_secret):
            raise HTTPException(status.HTTP_409_CONFLICT, "Configura primero las credenciales de IGDB en Ajustes")
        titles, each = collection.shots_per_item(len(release.meta.pack_items), count)
        client = IgdbClient(cfg.igdb_client_id, cfg.igdb_client_secret)
        urls: list[str] = []
        try:
            for item in collection.spread(release.meta.pack_items, titles):
                found = await client.resolve(item.title, item.platform, item.year)
                if found.game and found.confidence == "high":
                    pool = screenshot_urls(found.game, 50)
                    urls += random.sample(pool, min(each, len(pool)))
        except IgdbError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
        finally:
            await client.aclose()
        if not urls:
            raise HTTPException(status.HTTP_409_CONFLICT, "IGDB no tiene imágenes de los juegos de este pack")
        folder.mkdir(parents=True, exist_ok=True)
        out: list[str] = []
        try:
            async with httpx.AsyncClient(timeout=30) as http:
                for n, url in enumerate(urls[:count], 1):
                    resp = await http.get(url)
                    resp.raise_for_status()
                    path = folder / f"img-{n:02d}.jpg"
                    path.write_bytes(resp.content)
                    out.append(await host.upload(path))
        except (httpx.HTTPError, ImageHostError, OSError) as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"{type(exc).__name__}: {exc}") from exc
        return out
    videos: list[Path] = []
    for item in release.meta.pack_items:
        try:
            videos.append(await asyncio.to_thread(representative_video, release.path / item.path))
        except FileNotFoundError:
            continue
    if not videos:
        raise HTTPException(status.HTTP_409_CONFLICT, "No hay vídeos de donde capturar")
    try:
        shots = await asyncio.to_thread(lambda: collection.capture_pack(
            videos, count, folder, randomize=True, tonemap=cfg.screenshot_tonemap, optimize=cfg.screenshot_optimize,
            on_note=lambda note: jobs_db.add_event(job.id, note, stage="screenshots")))
        return [await host.upload(s) for s in shots]
    except (ImageHostError, OSError) as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"{type(exc).__name__}: {exc}") from exc


@router.post("/{job_id}/screenshots")
async def new_screenshots(job_id: int, body: NewShots, user: User = Depends(current_user),
                          _rate: None = Depends(limited("screenshots", 20, 60))) -> dict:
    """Replace the screenshots with freshly captured ones (different frames), uploaded to the image host."""
    job = owned_job(job_id, user)
    release = _review_release(job)
    if job.dry_run:
        raise HTTPException(status.HTTP_409_CONFLICT, "Los trabajos dry-run no suben imágenes al host")
    app_settings = load_settings()
    hosts = [build_image_host(h.kind, h.api_key) for h in app_settings.image_hosts]
    if not hosts or not job.output_path:
        raise HTTPException(status.HTTP_409_CONFLICT, "Configura primero un host de imágenes en Ajustes")
    if release.meta.is_pack:
        if body.times:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "En un pack las capturas se reparten entre sus títulos: no se pueden pedir por instante")
        urls = await _pack_shots(job, release, body.count, FallbackHost(hosts), app_settings)
        release.screenshot_urls = urls
        jobs_db.update_job(job_id, release=release.model_dump(mode="json"))
        jobs_db.add_event(job_id, f"Se hicieron {len(urls)} capturas nuevas repartidas por el pack", stage="review")
        return jobs_db.job_dict(job_id)
    if release.meta.kind is MediaKind.GAME:
        if body.times:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Un juego no tiene vídeo: sus imágenes son las de IGDB")
        urls = await _igdb_shots(job, release, body.count, FallbackHost(hosts), app_settings)
        release.screenshot_urls = urls
        jobs_db.update_job(job_id, release=release.model_dump(mode="json"))
        jobs_db.add_event(job_id, f"Se eligieron {len(urls)} imágenes de IGDB", stage="review")
        return jobs_db.job_dict(job_id)
    try:
        times = parse_times(body.times) if body.times else None
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if times is not None and not 1 <= len(times) <= 12:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Indica entre 1 y 12 instantes")
    try:
        video = await asyncio.to_thread(representative_video, Path(job.output_path))
        folder = get_settings().data_dir / "work" / jobs_db.job_tag(job) / "screens"
        shots = await asyncio.to_thread(
            lambda: take_screenshots(
                video, folder, body.count, randomize=True, times=times, tonemap=app_settings.screenshot_tonemap,
                optimize=app_settings.screenshot_optimize,
                on_note=lambda note: jobs_db.add_event(job_id, note, stage="screenshots"))
        )
        host = FallbackHost(hosts)
        urls = [await host.upload(s) for s in shots]
    except BadTime as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except (ScreenshotError, ImageHostError, OSError) as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"{type(exc).__name__}: {exc}") from exc
    release.screenshot_urls = urls
    jobs_db.update_job(job_id, release=release.model_dump(mode="json"))
    jobs_db.add_event(job_id, f"Se hicieron {len(urls)} capturas nuevas", stage="review")
    return jobs_db.job_dict(job_id)


@router.put("/{job_id}/screenshots")
def keep_screenshots(job_id: int, body: KeepShots, user: User = Depends(current_user)) -> dict:
    """Keep only the listed screenshots (in their current order); used to drop the ones you dislike."""
    job = owned_job(job_id, user)
    release = _review_release(job)
    unknown = [u for u in body.urls if u not in release.screenshot_urls]
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Solo se pueden conservar capturas que ya existen")
    release.screenshot_urls = [u for u in release.screenshot_urls if u in body.urls]
    jobs_db.update_job(job_id, release=release.model_dump(mode="json"))
    jobs_db.add_event(job_id, f"Se conservan {len(release.screenshot_urls)} capturas", stage="review")
    return jobs_db.job_dict(job_id)


@router.get("/{job_id}/torrents/{tracker}")
def download_torrent(job_id: int, tracker: str, user: User = Depends(current_user)) -> FileResponse:
    """The .torrent built for one tracker (kept after the upload, also for dry-runs)."""
    job = owned_job(job_id, user)
    if tracker not in job.trackers:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ese tracker no está en este trabajo")
    folder = get_settings().data_dir / "work" / jobs_db.job_tag(job) / "torrents"
    matches = sorted(folder.glob(f"*.{glob.escape(tracker)}.torrent")) if folder.is_dir() else []
    if not matches:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Todavía no se ha creado el .torrent de este tracker")
    return FileResponse(matches[0], media_type="application/x-bittorrent", filename=matches[0].name)


@router.post("/{job_id}/duplicates")
async def check_duplicates(job_id: int, body: PreviewBody, user: User = Depends(current_user)) -> list[dict]:
    """Ask each tracker whether this release already exists (read-only searches)."""
    job = owned_job(job_id, user)
    release = _draft_release(job, body)
    results = []
    for cfg in _pending_trackers(job):
        tracker = Unit3dTracker(cfg)
        try:
            results.append({"tracker": cfg.name, "duplicate": await tracker.find_duplicate(release), "error": None})
        except Exception as exc:  # one unreachable tracker must not hide the others' answers
            results.append({"tracker": cfg.name, "duplicate": None, "error": _reason(exc)})
        finally:
            await tracker.aclose()
    return results


@router.post("/{job_id}/preview")
def preview_description(job_id: int, body: PreviewBody, user: User = Depends(current_user)) -> dict:
    """Render the description exactly as each selected tracker would receive it. Sends nothing."""
    job = owned_job(job_id, user)
    release = _draft_release(job, body)
    app_settings = load_settings()
    trackers = []
    for name in job.trackers:
        cfg = app_settings.effective_tracker(name)
        if cfg:
            trackers.append({
                "name": name,
                "bbcode": describe_for(cfg, release, job.anonymous),
                "signature": pick_signature(cfg, job.anonymous),   # the one the upload will really use
                "base": base_description(release, name, cfg.description_template, cfg.screenshot_width, cfg.screenshot_links),
                "custom": name in release.description_overrides,
            })
    return {
        "name": release.name,
        "base": base_description(release, None, app_settings.description_template),
        "generated": default_description(release, app_settings.description_template),
        "trackers": trackers,
    }
