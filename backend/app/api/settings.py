from __future__ import annotations

import asyncio
import sqlite3
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select

from app import audit, backupcrypto, keyrotation, qbit_import, restore, session, sessions
from app.api.deps import admin_user, current_user, get_runner, session_user
from app.api.limits import limited
from app.arr import ArrConfig
from app.backup import backup_path, list_backups, make_backup
from app.cleanup import purge_old_jobs
from app.config import get_settings
from app.db import session_scope
from app.diagnostics import run_diagnostics
from app.diskspace import GIB, disk_usage
from app.guards import InvalidSource
from app.notify import CHAT_RE, TOKEN_RE, TelegramClient, TelegramConfig, TelegramError
from app.orm import Job, JobStatus, Role, User, utcnow
from app.orphans import delete_orphans, find_orphans
from app.pathmaps import PathMap
from app.restart import schedule_restart
from app.romm import RommConfig
from app.runner import JobRunner
from app.security import create_token, verify_password
from app.settings_store import load_settings, masked_view, merge_import, save_settings
from app.statistics import Row, overview
from app.trackericons import icon_for
from app.uploader.config_import import import_config, parse_config_text
from app.uploader.description import MAX_TEMPLATE, PLACEHOLDERS, unknown_placeholders
from app.uploader.games import VARIANT_LABELS
from app.uploader.imagehost import IMAGE_HOST_KINDS, ImageHostConfig
from app.uploader.nametemplate import NAME_PLACEHOLDERS, unknown_name_placeholders
from app.uploader.qbit import QbitConfig
from app.uploader.trackers.unit3d import Unit3dConfig, Unit3dTracker
from app.watcher import prepare_folder

router = APIRouter(prefix="/api", tags=["settings"])


class QbitUpdate(BaseModel):
    host: str
    port: int = Field(ge=1, le=65535)
    username: str = ""
    password: str | None = None  # None/empty keeps the stored password
    category: str | None = None
    tags: list[str] = []
    verify_certificate: bool = True
    content_layout: Literal["Original", "Subfolder", "NoSubfolder"] | None = None
    start_paused: bool = False
    torrent_storage_dir: str | None = None
    seed_ratio_limit: float | None = Field(default=None, ge=0, le=1000)
    seed_time_limit: int | None = Field(default=None, ge=0, le=5_256_000)
    seed_action: Literal["none", "pause"] = "none"


class ArrUpdate(BaseModel):
    url: str
    api_key: str | None = None            # None/empty keeps the stored key
    quality_profile_id: int = Field(default=0, ge=0)
    rename_before_upload: bool = False
    root_folder: str = Field(default="", max_length=500)
    move_to_library: bool = False
    tag: str = Field(default="autouploadrr", max_length=50)
    release_group: str = Field(default="AutoUploadrr", max_length=50)


class RommUpdate(BaseModel):
    url: str
    token: str | None = None              # None/empty keeps the stored token
    library_path: str = Field(default="", max_length=500)
    upload_mode: Literal["auto", "game", "platform"] = "auto"
    auto_add: bool = True
    move_to_library: bool = False


class ImageHostUpdate(BaseModel):
    kind: str
    api_key: str | None = None  # None/empty keeps the stored key of the same kind


class TelegramUpdate(BaseModel):
    enabled: bool
    bot_token: str | None = None  # None/empty keeps the stored token
    chat_id: str = ""
    notify_review: bool = True
    notify_done: bool = True
    notify_failed: bool = True
    link_base_url: str = ""
    interactive: bool = True
    forget_token: bool = False


class TelegramProbe(BaseModel):
    """Try Telegram with the values on screen; anything left out falls back to what is saved."""

    bot_token: str | None = None
    chat_id: str | None = None


class GeneralUpdate(BaseModel):
    """Every field is optional: what is left out stays as it is."""

    tmdb_api_key: str | None = None  # "" clears
    igdb_client_id: str | None = None  # "" clears
    igdb_client_secret: str | None = None  # "" clears
    image_hosts: list[ImageHostUpdate] | None = None  # the whole ordered list
    screenshots: int | None = Field(default=None, ge=0, le=12)
    screenshot_width: int | None = Field(default=None, ge=100, le=1200)
    screenshot_tonemap: bool | None = None
    screenshot_optimize: bool | None = None
    add_trailer: bool | None = None
    max_uploads: int | None = Field(default=None, ge=0, le=20)
    min_free_gb: float | None = Field(default=None, ge=0, le=100000)
    hook_path_maps: list[PathMap] | None = Field(default=None, max_length=20)   # the whole list
    backup_enabled: bool | None = None
    backup_keep: int | None = Field(default=None, ge=1, le=60)
    backup_encrypt: bool | None = None
    backup_passphrase: str | None = Field(default=None, max_length=200)   # "" removes it
    tracker_retries: int | None = Field(default=None, ge=0, le=5)
    tracker_retry_delay: int | None = Field(default=None, ge=1, le=120)
    job_retention_days: int | None = Field(default=None, ge=0, le=3650)
    watch_enabled: bool | None = None
    watch_dir: str | None = Field(default=None, max_length=500)
    watch_trackers: list[str] | None = None
    watch_anonymous: bool | None = None
    watch_dry_run: bool | None = None
    qbit_import_enabled: bool | None = None
    qbit_import_category: str | None = Field(default=None, max_length=60)
    qbit_import_trackers: list[str] | None = None
    default_trackers: list[str] | None = None
    game_variants_skip: list[str] | None = None
    dupe_similarity: int | None = Field(default=None, ge=50, le=100)
    size_tolerance: float | None = Field(default=None, ge=0, le=50)
    description_template: str | None = Field(default=None, max_length=MAX_TEMPLATE)
    name_template: str | None = Field(default=None, max_length=400)
    name_template_disc: str | None = Field(default=None, max_length=400)
    name_template_game: str | None = Field(default=None, max_length=400)
    use_global_sigs: bool | None = None
    global_sig: str | None = Field(default=None, max_length=5000)
    global_anon_sig: str | None = Field(default=None, max_length=5000)
    global_pr_sig: str | None = Field(default=None, max_length=5000)
    global_anon_pr_sig: str | None = Field(default=None, max_length=5000)
    qbit: QbitUpdate | None = None
    clear_qbit: bool = False
    arr_auto_add: bool | None = None
    radarr: ArrUpdate | None = None
    clear_radarr: bool = False
    sonarr: ArrUpdate | None = None
    clear_sonarr: bool = False
    romm: RommUpdate | None = None
    clear_romm: bool = False
    telegram: TelegramUpdate | None = None


class TrackerUpdate(BaseModel):
    """Create or edit a tracker. Anything left out (None) keeps its stored value."""

    base_url: str
    api_key: str | None = None
    announce_url: str | None = None
    signature: str | None = Field(default=None, max_length=5000)
    anon_signature: str | None = Field(default=None, max_length=5000)
    pr_signature: str | None = Field(default=None, max_length=5000)
    anon_pr_signature: str | None = Field(default=None, max_length=5000)
    anon: bool | None = None
    personal_release: bool | None = None
    staff_flags: list[Literal["internal", "featured", "free", "doubleup", "refundable", "sticky"]] | None = None
    username: str | None = Field(default=None, max_length=100)
    min_screenshots: int | None = Field(default=None, ge=0, le=12)
    require_imdb: bool | None = None
    min_description_chars: int | None = Field(default=None, ge=0, le=20000)
    max_name_length: int | None = Field(default=None, ge=0, le=500)
    banned_groups: list[str] | None = Field(default=None, max_length=200)
    name_pattern: str | None = Field(default=None, max_length=200)
    scene_names: bool | None = None
    name_style: Literal["dots", "spaces"] | None = None
    description_template: str | None = Field(default=None, max_length=MAX_TEMPLATE)
    name_template: str | None = Field(default=None, max_length=400)
    name_template_disc: str | None = Field(default=None, max_length=400)
    name_template_game: str | None = Field(default=None, max_length=400)
    language_codes: dict[str, str] | None = None
    screenshot_width: int | None = Field(default=None, ge=0, le=1200)
    screenshot_links: bool | None = None
    require_direct_images: bool | None = None
    forbidden_file_chars: bool | None = None
    use_general_name: bool | None = None
    source_tag: str | None = Field(default=None, max_length=40)
    category_ids: dict[str, int] | None = None
    type_ids: dict[str, int] | None = None
    resolution_ids: dict[str, int] | None = None
    game_category_ids: dict[str, int] | None = None
    game_type_ids: dict[str, int] | None = None
    game_groups: dict[str, str] | None = None
    games: bool | None = None


class ImportBody(BaseModel):
    content: str = Field(min_length=1, max_length=2_000_000)


@router.get("/trackers")
def tracker_names(_: User = Depends(current_user)) -> list[str]:
    return sorted(t.name for t in load_settings().trackers)


@router.get("/trackers/{name}/icon")
async def tracker_icon(name: str, _: User = Depends(session_user)) -> Response:
    """The tracker's own icon (kept on disk), or 404 so the panel simply shows no icon."""
    entry = next((t for t in load_settings().trackers if t.name == name), None)
    found = await icon_for(get_settings().data_dir / "tracker-icons", entry.base_url) if entry else None
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sin icono")
    return Response(found[0], media_type=found[1], headers={"Cache-Control": "private, max-age=86400", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'", "X-Content-Type-Options": "nosniff"})


@router.get("/trackers/games")
def tracker_names_with_games(_: User = Depends(current_user)) -> list[str]:
    """The trackers that take games, so the new-job form can tell which ones a game can go to."""
    return sorted(t.name for t in load_settings().trackers if t.accepts_games())


@router.get("/trackers/default")
def default_trackers(_: User = Depends(current_user)) -> list[str]:
    """Trackers preselected in the new-job form (only ones that still exist)."""
    s = load_settings()
    known = {t.name for t in s.trackers}
    return [n for n in s.default_trackers if n in known]


@router.get("/settings")
def get_settings_view(_: User = Depends(admin_user)) -> dict:
    return masked_view(load_settings())


@router.put("/settings/general")
def update_general(body: GeneralUpdate, request: Request, _: User = Depends(admin_user)) -> dict:
    s = load_settings()
    if body.tmdb_api_key is not None:
        s.tmdb_api_key = body.tmdb_api_key or None
    if body.igdb_client_id is not None:
        s.igdb_client_id = body.igdb_client_id.strip() or None
    if body.igdb_client_secret is not None:
        s.igdb_client_secret = body.igdb_client_secret.strip() or None
    if body.image_hosts is not None:
        old = {h.kind: h.api_key for h in s.image_hosts}
        hosts: list[ImageHostConfig] = []
        for h in body.image_hosts:
            if h.kind not in IMAGE_HOST_KINDS:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Host de imágenes no soportado: {h.kind!r}")
            key = h.api_key or old.get(h.kind, "")
            if IMAGE_HOST_KINDS[h.kind] and not key:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{h.kind} necesita una API key")
            if all(x.kind != h.kind for x in hosts):
                hosts.append(ImageHostConfig(kind=h.kind, api_key=key if IMAGE_HOST_KINDS[h.kind] else ""))
        s.image_hosts = hosts
    if body.default_trackers is not None:
        known = {t.name for t in s.trackers}
        unknown = [n for n in body.default_trackers if n not in known]
        if unknown:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Trackers desconocidos: {', '.join(unknown)}")
        s.default_trackers = list(dict.fromkeys(body.default_trackers))
    if body.game_variants_skip is not None:
        unknown = [v for v in body.game_variants_skip if v not in VARIANT_LABELS]
        if unknown:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Variantes desconocidas: {', '.join(unknown)}")
        s.game_variants_skip = list(dict.fromkeys(body.game_variants_skip))
    if body.watch_trackers is not None:
        unknown = [n for n in body.watch_trackers if n not in {t.name for t in s.trackers}]
        if unknown:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Trackers desconocidos: {', '.join(unknown)}")
        s.watch_trackers = list(dict.fromkeys(body.watch_trackers))
    _check_template(body.description_template)
    for text in (body.name_template, body.name_template_disc, body.name_template_game):
        unknown = unknown_name_placeholders(text or "")
        if unknown:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                f"Plantilla del nombre: marcador(es) desconocido(s) {', '.join('{' + n + '}' for n in unknown)}. "
                                f"Los válidos son {', '.join('{' + n + '}' for n in NAME_PLACEHOLDERS)}")
    if body.backup_passphrase is not None:
        if body.backup_passphrase and len(body.backup_passphrase) < backupcrypto.MIN_PASSPHRASE:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"La contraseña de las copias necesita al menos {backupcrypto.MIN_PASSPHRASE} caracteres")
        s.backup_passphrase = body.backup_passphrase or None
    if body.qbit_import_trackers is not None:
        unknown = [n for n in body.qbit_import_trackers if n not in {t.name for t in s.trackers}]
        if unknown:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Trackers desconocidos: {', '.join(unknown)}")
        s.qbit_import_trackers = list(dict.fromkeys(body.qbit_import_trackers))
    if body.qbit_import_category is not None:
        s.qbit_import_category = body.qbit_import_category.strip()
    if body.qbit_import_enabled is not None:
        s.qbit_import_enabled = body.qbit_import_enabled
    if body.watch_dir is not None:
        try:
            s.watch_dir = prepare_folder(body.watch_dir, get_settings().allowed_roots) if body.watch_dir.strip() else ""
        except InvalidSource as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Carpeta vigilada: {exc}") from exc
    for field in ("watch_enabled", "watch_anonymous", "watch_dry_run"):
        value = getattr(body, field)
        if value is not None:
            setattr(s, field, value)
    if s.watch_enabled:
        usable = [n for n in (s.watch_trackers or s.default_trackers) if s.tracker(n)]
        if not s.watch_dir or not usable:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "Para activar la carpeta vigilada indica la carpeta y al menos un tracker (o trackers por defecto)")
    for field in ("screenshots", "screenshot_width", "screenshot_tonemap", "screenshot_optimize", "add_trailer",
                  "hook_path_maps", "max_uploads",
                  "min_free_gb", "backup_enabled", "backup_keep", "backup_encrypt", "tracker_retries", "tracker_retry_delay", "job_retention_days",
                  "dupe_similarity", "size_tolerance",
                  "description_template", "name_template", "name_template_disc", "name_template_game", "use_global_sigs", "global_sig", "global_anon_sig", "global_pr_sig", "global_anon_pr_sig"):
        value = getattr(body, field)
        if value is not None:
            setattr(s, field, value)
    if body.clear_qbit:
        s.qbit = None
    elif body.qbit:
        old_password = s.qbit.password if s.qbit else ""
        data: dict[str, Any] = body.qbit.model_dump()
        data["password"] = body.qbit.password or old_password
        data["torrent_storage_dir"] = (body.qbit.torrent_storage_dir or "").strip() or None
        s.qbit = QbitConfig(**data)
    if body.arr_auto_add is not None:
        s.arr_auto_add = body.arr_auto_add
    for name in ("radarr", "sonarr"):
        update = getattr(body, name)
        if getattr(body, f"clear_{name}"):
            setattr(s, name, None)
        elif update:
            old = getattr(s, name)
            try:
                setattr(s, name, ArrConfig(url=update.url, api_key=(update.api_key or "").strip() or (old.api_key if old else ""),
                                           quality_profile_id=update.quality_profile_id,
                                           rename_before_upload=update.rename_before_upload, root_folder=update.root_folder.strip(),
                                           move_to_library=update.move_to_library, tag=update.tag, release_group=update.release_group))
            except ValidationError as exc:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{name.capitalize()}: {_first_message(exc)}") from exc
    if body.clear_romm:
        s.romm = None
    elif body.romm:
        try:
            s.romm = RommConfig(url=body.romm.url, token=(body.romm.token or "").strip() or (s.romm.token if s.romm else ""),
                                library_path=body.romm.library_path.strip(), upload_mode=body.romm.upload_mode, auto_add=body.romm.auto_add,
                                move_to_library=body.romm.move_to_library)
        except ValidationError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"RomM: {_first_message(exc)}") from exc
    if body.telegram:
        t = body.telegram
        token = "" if t.forget_token else (t.bot_token or s.telegram.bot_token)
        try:
            s.telegram = TelegramConfig(
                enabled=t.enabled, bot_token=token, chat_id=t.chat_id, notify_review=t.notify_review,
                notify_done=t.notify_done, notify_failed=t.notify_failed, link_base_url=t.link_base_url,
                interactive=t.interactive,
            )
        except ValidationError as exc:
            first = exc.errors()[0]
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Telegram: {first['msg'].removeprefix('Value error, ')}") from exc
        if s.telegram.enabled and not (s.telegram.bot_token and s.telegram.chat_id):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Para activar Telegram hacen falta el token del bot y el chat ID")
    if s.backup_encrypt and not s.backup_passphrase:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Para cifrar las copias indica una contraseña")
    if s.qbit_import_enabled:
        problem = qbit_import.check_config(s)
        if problem:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Importar de qBittorrent: {problem}")
    save_settings(s)
    audit.record("settings.update", request=request, detail="campos: " + ", ".join(sorted(body.model_fields_set)))
    return masked_view(s)


def _probe_values(body: TelegramProbe) -> tuple[str, str]:
    saved = load_settings().telegram
    return (body.bot_token or "").strip() or saved.bot_token, (body.chat_id or "").strip() or saved.chat_id


class CleanupBody(BaseModel):
    days: int | None = Field(default=None, ge=1, le=3650)  # None uses the saved setting


@router.post("/settings/cleanup")
def cleanup_now(body: CleanupBody, request: Request, _: User = Depends(admin_user)) -> dict:
    """Delete finished jobs older than N days right now (media files are never touched)."""
    days = body.days or load_settings().job_retention_days
    if days <= 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "Indica primero cuántos días")
    deleted = purge_old_jobs(days, data_dir=get_settings().data_dir)
    audit.record("history.purge", request=request, detail=f"{deleted} trabajo(s) con más de {days} días")
    return {"deleted": deleted, "days": days}


class RotateBody(BaseModel):
    password: str = Field(min_length=1, max_length=128)


@router.post("/settings/rotate-key")
def rotate_key(body: RotateBody, request: Request, response: Response, admin: User = Depends(admin_user),
               _rate: None = Depends(limited("rotate-key", 5, 3600))) -> dict:
    """Replace the secret key that protects stored API keys and 2FA secrets and signs logins. Needs your password. Everyone is signed
    out except you; backups made before this can only be restored with the old key, which is not kept."""
    if not verify_password(body.password, admin.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "La contraseña actual no es correcta")
    try:
        counts = keyrotation.rotate(get_settings())
    except keyrotation.RotationError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    sessions.revoke_all_everyone()                                  # tokens signed with the old key are dead anyway
    token = create_token(admin.id, admin.role, admin.password_hash, sessions.create(request, admin.id))
    session.set_cookie(response, request, token)                    # you stay in
    audit.record("secret.rotate", request=request, detail=f"{counts['settings']} ajustes, {counts['two_factor']} claves 2FA")
    return {"rotated": counts, "token": token}


@router.get("/settings/backups")
def backups(_: User = Depends(admin_user)) -> dict:
    data_dir = get_settings().data_dir
    return {"items": list_backups(data_dir), "pending": restore.pending(data_dir), "last_restore": restore.last_result(data_dir)}


class RestoreBody(BaseModel):
    passphrase: str | None = Field(default=None, max_length=200)   # for a sealed copy; the saved one is tried when left out


@router.post("/settings/backups/{name}/restore")
def restore_backup(name: str, request: Request, body: RestoreBody | None = None, _: User = Depends(admin_user)) -> dict:
    """Check a copy and mark it to replace the database at the next start (the swap never happens under a running server)."""
    data_dir = get_settings().data_dir
    try:
        restore.stage(data_dir, name, (body.passphrase if body else None) or load_settings().backup_passphrase)
    except restore.RestoreError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    audit.record("backup.restore", request=request, target=name, detail="preparada para el próximo arranque")
    return {"pending": name}


@router.delete("/settings/restore", status_code=status.HTTP_204_NO_CONTENT)
def cancel_restore(request: Request, _: User = Depends(admin_user)) -> None:
    if restore.cancel(get_settings().data_dir):
        audit.record("backup.restore_cancel", request=request)


class RestartBody(BaseModel):
    force: bool = False


@router.post("/settings/restart")
async def restart_server(body: RestartBody, request: Request, _: User = Depends(admin_user),
                         _rate: None = Depends(limited("restart", 5, 600))) -> dict:
    """Stop the server in a second so Docker (restart: unless-stopped) starts it again, e.g. to apply a staged restore."""
    with session_scope() as db:
        busy = db.scalar(select(func.count()).select_from(Job).where(
            Job.status.in_([JobStatus.QUEUED.value, JobStatus.PROCESSING.value, JobStatus.UPLOADING.value]))) or 0
    if busy and not body.force:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Hay {busy} trabajo(s) en marcha o en cola: reiniciar ahora los interrumpe")
    audit.record("server.restart", request=request, detail=f"{busy} trabajo(s) activos" if busy else "")
    schedule_restart()
    return {"restarting": True}


@router.post("/settings/backups", status_code=status.HTTP_201_CREATED)
async def backup_now(request: Request, _: User = Depends(admin_user), _rate: None = Depends(limited("backup", 10, 60))) -> dict:
    """Copy the database right now (also prunes old copies to the configured number)."""
    try:
        cfg = load_settings()
        made = await asyncio.to_thread(make_backup, get_settings().data_dir, keep=cfg.backup_keep,
                                       passphrase=cfg.backup_passphrase if cfg.backup_encrypt else None)
        audit.record("backup.create", request=request, target=made["name"])
        return made
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"No se pudo crear la copia: {type(exc).__name__}") from exc


@router.get("/settings/backups/{name}")
def download_backup(name: str, _: User = Depends(admin_user)) -> FileResponse:
    path = backup_path(get_settings().data_dir, name)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe esa copia")
    return FileResponse(path, media_type="application/vnd.sqlite3", filename=name)


@router.delete("/settings/backups/{name}", status_code=status.HTTP_204_NO_CONTENT)
def delete_backup(name: str, request: Request, _: User = Depends(admin_user)) -> None:
    path = backup_path(get_settings().data_dir, name)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe esa copia")
    path.unlink()
    audit.record("backup.delete", request=request, target=name)


class OrphanRef(BaseModel):
    kind: Literal["media", "work"]
    name: str = Field(max_length=100)


class OrphanDelete(BaseModel):
    items: list[OrphanRef] = Field(min_length=1, max_length=500)


@router.get("/settings/orphans")
def list_orphans(_: User = Depends(admin_user)) -> dict:
    """Job folders (leftover files) that no job in the database owns any more."""
    settings = get_settings()
    return {"items": find_orphans(settings.upload_root, settings.data_dir)}


@router.post("/settings/orphans/delete")
def remove_orphans(body: OrphanDelete, request: Request, _: User = Depends(admin_user)) -> dict:
    """Delete the listed leftovers. Each is checked again first, so a folder that got an owner meanwhile is skipped."""
    settings = get_settings()
    result = delete_orphans([(i.kind, i.name) for i in body.items], settings.upload_root, settings.data_dir)
    audit.record("orphans.delete", request=request, detail=f"{len(result['deleted'])} carpeta(s), {result['freed']} bytes")
    return result


@router.get("/settings/watch/status")
def watch_status(runner: JobRunner = Depends(get_runner), _: User = Depends(admin_user)) -> dict:
    return runner.watcher.status


@router.post("/settings/watch/scan")
async def watch_scan(runner: JobRunner = Depends(get_runner), _: User = Depends(admin_user)) -> dict:
    """Look at the watched folder right now instead of waiting for the next round (every 30 s)."""
    result = await runner.scan_watched_folder()
    return {"created": result.created, "waiting": result.waiting, "known": result.known, "error": result.error}


@router.post("/settings/watch/forget")
def watch_forget(runner: JobRunner = Depends(get_runner), _: User = Depends(admin_user)) -> dict:
    """Forget which files were already queued, so the next scan picks up everything in the folder again."""
    return {"forgotten": runner.watcher.forget()}


@router.get("/settings/qbit-import/status")
def qbit_import_status(runner: JobRunner = Depends(get_runner), _: User = Depends(admin_user)) -> dict:
    return runner.qbit_status


@router.post("/settings/qbit-import/scan")
async def qbit_import_scan(runner: JobRunner = Depends(get_runner), _: User = Depends(admin_user)) -> dict:
    """Ask qBittorrent right now instead of waiting for the next round (every 60 s)."""
    result = await runner.scan_qbit_import()
    return {"created": result.created, "waiting": result.waiting, "known": result.known, "skipped": result.skipped, "error": result.error}


@router.post("/settings/qbit-import/forget")
def qbit_import_forget(_: User = Depends(admin_user)) -> dict:
    """Forget which torrents were imported, so the ones still in the category are offered again."""
    return {"forgotten": qbit_import.forget()}


@router.post("/settings/telegram/test")
async def telegram_test(body: TelegramProbe, _: User = Depends(admin_user)) -> dict:
    """Send a test message using the values on screen (or the saved ones)."""
    token, chat = _probe_values(body)
    if not TOKEN_RE.match(token) or not CHAT_RE.match(chat):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Rellena primero un token de bot y un chat ID válidos")
    client = TelegramClient(token)
    try:
        await client.send(chat, "✅ <b>AutoUploadrr</b>\nLas notificaciones de Telegram funcionan.")
    except TelegramError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()
    return {"ok": True}


@router.post("/settings/telegram/chats")
async def telegram_chats(body: TelegramProbe, _: User = Depends(admin_user)) -> list[dict]:
    """Chats that have written to the bot lately: send it /start, then call this to read the chat id."""
    token, _chat = _probe_values(body)
    if not TOKEN_RE.match(token):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Rellena primero un token de bot válido")
    client = TelegramClient(token)
    try:
        return await client.chats()
    except TelegramError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        await client.aclose()


def _check_template(text: str | None) -> None:
    unknown = unknown_placeholders(text or "")
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"Plantilla de descripción: marcador(es) desconocido(s) {', '.join('{' + n + '}' for n in unknown)}. "
                            f"Los válidos son {', '.join('{' + n + '}' for n in PLACEHOLDERS)}")


def _first_message(exc: ValidationError) -> str:
    text = str(exc.errors()[0]["msg"]).removeprefix("Value error, ")
    return text[:1].upper() + text[1:]


def _tracker_detail(t: Unit3dConfig) -> dict:
    """Everything editable about one tracker. The API key and passkey are never included."""
    return {
        "name": t.name, "base_url": t.base_url, "api_key_set": bool(t.api_key), "announce_set": bool(t.announce_url),
        "signature": t.signature, "anon_signature": t.anon_signature,
        "pr_signature": t.pr_signature, "anon_pr_signature": t.anon_pr_signature,
        "anon": t.anon, "personal_release": t.personal_release, "staff_flags": t.staff_flags, "username": t.username, "min_screenshots": t.min_screenshots,
        "require_imdb": t.require_imdb, "min_description_chars": t.min_description_chars,
        "max_name_length": t.max_name_length, "banned_groups": t.banned_groups, "name_pattern": t.name_pattern,
        "scene_names": t.scene_names, "name_style": t.name_style, "description_template": t.description_template,
        "name_template": t.name_template, "name_template_disc": t.name_template_disc, "name_template_game": t.name_template_game, "language_codes": t.language_codes,
        "screenshot_width": t.screenshot_width, "screenshot_links": t.screenshot_links, "require_direct_images": t.require_direct_images,
        "forbidden_file_chars": t.forbidden_file_chars, "use_general_name": t.use_general_name, "source_tag": t.source_tag, "category_ids": t.category_ids, "type_ids": t.type_ids,
        "resolution_ids": t.resolution_ids,
        "game_category_ids": t.game_category_ids, "game_type_ids": t.game_type_ids, "game_groups": t.game_groups, "games": t.accepts_games(),
    }


@router.get("/settings/trackers/{name}")
def get_tracker(name: str, _: User = Depends(admin_user)) -> dict:
    tracker = load_settings().tracker(name)
    if tracker is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe ese tracker")
    return _tracker_detail(tracker)


@router.put("/settings/trackers/{name}")
def upsert_tracker(name: str, body: TrackerUpdate, request: Request, _: User = Depends(admin_user)) -> dict:
    s = load_settings()
    existing = s.tracker(name)
    data: dict[str, Any] = existing.model_dump() if existing else {"name": name, "api_key": "", "announce_url": ""}
    data["base_url"] = body.base_url.rstrip("/")
    for field in ("api_key", "announce_url"):  # empty keeps the stored secret; pasted spaces/newlines are dropped
        value = (getattr(body, field) or "").strip()
        if value:
            data[field] = value
    for field in ("signature", "anon_signature", "pr_signature", "anon_pr_signature", "anon", "personal_release", "staff_flags", "username",
                  "min_screenshots", "require_imdb", "min_description_chars", "max_name_length", "scene_names", "name_style", "name_pattern", "description_template",
                  "name_template", "name_template_disc", "name_template_game", "screenshot_width", "screenshot_links", "require_direct_images", "forbidden_file_chars", "use_general_name",
                  "category_ids", "type_ids", "resolution_ids", "game_category_ids", "game_type_ids", "game_groups", "games"):
        value = getattr(body, field)
        if value is not None:
            data[field] = value
    _check_template(body.description_template)
    if body.language_codes is not None:
        data["language_codes"] = {k.strip().lower(): v.strip().upper() for k, v in body.language_codes.items() if k.strip() and v.strip()}
    if body.banned_groups is not None:
        groups: dict[str, str] = {}
        for group in body.banned_groups:
            if group.strip():
                groups.setdefault(group.strip().lower(), group.strip())      # one per name, ignoring case, first spelling kept
        data["banned_groups"] = list(groups.values())
    if body.source_tag is not None:
        data["source_tag"] = body.source_tag.strip() or None
    if not data["api_key"] or not data["announce_url"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Hacen falta la API key y la URL de announce")
    try:
        updated = Unit3dConfig(**data)
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, _first_message(exc)) from exc
    s.trackers = [t for t in s.trackers if t.name != name] + [updated]
    save_settings(s)
    audit.record("tracker.update" if existing else "tracker.create", request=request, target=name)
    return masked_view(s)


@router.post("/settings/trackers/{name}/check")
async def check_tracker(name: str, _: User = Depends(admin_user)) -> dict:
    """Try the saved tracker with read-only requests: address, API key and the ids in its tables."""
    cfg = load_settings().tracker(name)
    if cfg is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe ese tracker")
    tracker = Unit3dTracker(cfg)
    try:
        return await tracker.check_connection()
    finally:
        await tracker.aclose()


@router.delete("/settings/trackers/{name}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tracker(name: str, request: Request, _: User = Depends(admin_user)) -> None:
    s = load_settings()
    s.trackers = [t for t in s.trackers if t.name != name]
    s.default_trackers = [n for n in s.default_trackers if n != name]
    save_settings(s)
    audit.record("tracker.delete", request=request, target=name)


@router.post("/settings/import")
def import_uploadrr_config(body: ImportBody, request: Request, _: User = Depends(admin_user)) -> dict:
    """Merge an Uploadrr config.py. It is parsed as a literal, never executed."""
    try:
        imported = import_config(parse_config_text(body.content))
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    save_settings(merge_import(load_settings(), imported))
    audit.record("settings.import", request=request, detail="trackers: " + (", ".join(t.name for t in imported.trackers) or "ninguno"))
    return {
        "imported_trackers": [t.name for t in imported.trackers],
        "skipped": imported.skipped,
        "ignored": imported.ignored,
        "applied": sorted(imported.globals),
        "tmdb": bool(imported.tmdb_api_key),
        "image_hosts": [h.kind for h in imported.image_hosts],
        "qbit": bool(imported.qbit),
        "settings": masked_view(load_settings()),
    }


@router.post("/settings/diagnostics")
async def diagnostics(_: User = Depends(admin_user), _rate: None = Depends(limited("diagnostics", 6, 60))) -> dict:
    """Check every integration and tool the app relies on. Read-only: nothing is published, sent or changed."""
    items = await run_diagnostics(get_settings(), load_settings())
    return {"items": items, "ok": all(i["status"] in {"ok", "skipped"} for i in items)}


@router.get("/stats")
def stats(user: User = Depends(current_user)) -> dict:
    settings = get_settings()
    with session_scope() as db:
        rows = db.execute(select(Job.status, func.count()).group_by(Job.status)).all()
    counts = {s.value: 0 for s in JobStatus} | {status_: n for status_, n in rows}
    usage = disk_usage(settings.upload_root)       # the disk uploads fill, which is not always the one holding /data
    min_free = int(load_settings().min_free_gb * GIB)
    return {"jobs": counts, "disk": {"free": usage.free, "total": usage.total, "min_free": min_free}}


@router.get("/stats/overview")
def stats_overview(days: int = Query(default=30, ge=1, le=365), user: User = Depends(current_user)) -> dict:
    """Finished jobs per day, results per tracker and the most frequent errors over the last N days (your own jobs unless you are an admin)."""
    since = utcnow() - timedelta(days=days + 1)
    with session_scope() as db:
        query = select(Job).where(Job.updated_at >= since).limit(20000)
        if user.role != Role.ADMIN.value:
            query = query.where(Job.created_by == user.id)
        rows = [Row(j.status, j.dry_run, j.created_at, j.updated_at, j.error, list(j.results or [])) for j in db.scalars(query)]
    return overview(rows, days)


@router.get("/health")
def health() -> dict:
    return {"ok": True}
