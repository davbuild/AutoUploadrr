"""Jobs from qBittorrent: a torrent that finishes in a chosen category becomes a job that waits for your review.

Nothing here uploads anything; every job is created with the review step on. The scan runs in a worker thread (the
qBittorrent client is blocking). What was already imported is remembered by torrent hash, in the same table the watched
folder uses, under a ``qbit:`` key.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import qbittorrentapi
from sqlalchemy import select

from app import jobs
from app.db import session_scope
from app.guards import InvalidSource, validate_media_path
from app.orm import Role, User, WatchSeen, utcnow
from app.pathmaps import translate
from app.settings_store import AppSettings

KEY = "qbit:"
MAX_REPORTED = 10


@dataclass
class ImportResult:
    created: list[int] = field(default_factory=list)
    waiting: int = 0                 # in the category, not finished yet
    known: int = 0                   # imported earlier
    skipped: list[str] = field(default_factory=list)   # why some could not be imported (bounded)
    error: str | None = None


def check_config(cfg: AppSettings) -> str | None:
    """Why the import cannot run with these settings, or None."""
    if cfg.qbit is None:
        return "Configura primero qBittorrent"
    if not cfg.qbit_import_category.strip():
        return "Indica la categoría de qBittorrent de la que importar"
    if cfg.qbit_import_category.strip() == (cfg.qbit.category or ""):
        return "La categoría de importación no puede ser la misma en la que esta app siembra sus propias subidas"
    if not [n for n in (cfg.qbit_import_trackers or cfg.default_trackers) if cfg.tracker(n)]:
        return "Elige los trackers de la importación (o marca trackers por defecto)"
    return None


def _tags(torrent) -> set[str]:
    return {t.strip() for t in str(getattr(torrent, "tags", "") or "").split(",") if t.strip()}


def import_completed(cfg: AppSettings, roots: list[Path]) -> ImportResult:
    result = ImportResult()
    problem = check_config(cfg)
    if problem:
        result.error = problem
        return result
    qbit = cfg.qbit
    assert qbit is not None
    trackers = [n for n in (cfg.qbit_import_trackers or cfg.default_trackers) if cfg.tracker(n)]
    ours = {t.name for t in cfg.trackers}                 # seeds added by this app carry their tracker's name as a tag
    with session_scope() as db:
        owner = db.scalar(select(User.id).where(User.role == Role.ADMIN.value).order_by(User.id))
        seen = set(db.scalars(select(WatchSeen.path).where(WatchSeen.path.like(f"{KEY}%"))))
    if owner is None:
        result.error = "No hay ningún administrador al que asignar los trabajos"
        return result

    try:
        with qbittorrentapi.Client(
            host=qbit.host, port=qbit.port, username=qbit.username, password=qbit.password,
            VERIFY_WEBUI_CERTIFICATE=qbit.verify_certificate,
        ) as client:
            torrents = list(client.torrents_info(category=cfg.qbit_import_category.strip()))
    except qbittorrentapi.APIError as exc:
        result.error = f"qBittorrent: {type(exc).__name__}"
        return result

    for torrent in torrents:
        key = f"{KEY}{torrent.hash}"
        if float(getattr(torrent, "progress", 0) or 0) < 1:
            result.waiting += 1
            continue
        if key in seen:
            result.known += 1
            continue
        if _tags(torrent) & ours:
            _remember(key, None)                          # one of our own uploads: never a source
            continue
        try:
            source = str(validate_media_path(translate(str(torrent.content_path), cfg.hook_path_maps), roots))
        except InvalidSource as exc:
            if len(result.skipped) < MAX_REPORTED:
                result.skipped.append(f"{torrent.name}: {exc}")
            continue
        job_id = jobs.new_job(
            created_by=owner, source=source, trackers=trackers, anonymous=False,
            dry_run=False, review=True, note=f"Importado de qBittorrent: {torrent.name}",
        )
        _remember(key, job_id)
        result.created.append(job_id)
    return result


def _remember(key: str, job_id: int | None) -> None:
    with session_scope() as db:
        db.merge(WatchSeen(path=key, size=0, mtime=0, job_id=job_id, seen_at=utcnow()))


def forget() -> int:
    """Forget which torrents were imported, so the ones still in the category are offered again."""
    with session_scope() as db:
        rows = list(db.scalars(select(WatchSeen).where(WatchSeen.path.like(f"{KEY}%"))))
        for row in rows:
            db.delete(row)
        return len(rows)
