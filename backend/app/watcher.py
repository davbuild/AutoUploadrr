"""Watched folder: files and folders dropped into it become jobs that wait for your review.

Nothing here uploads anything. Every job it creates is queued with the review step on, so a person still
approves each one. The scan is meant to run in a worker thread (it walks the disk); creating the jobs is
done here, queueing them is left to the caller because the queue belongs to the event loop.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import delete, select

from app import jobs
from app.db import affected, session_scope
from app.guards import InvalidSource, validate_media_path
from app.orm import Role, User, WatchSeen, utcnow
from app.settings_store import AppSettings
from app.uploader.games import analyze
from app.uploader.mediainfo import VIDEO_EXTENSIONS, content_size, list_videos

SETTLE_SECONDS = 60   # a file touched more recently than this may still be being copied
PARTIAL_SUFFIXES = (".part", ".!qb", ".tmp", ".crdownload", ".download", ".aria2", ".filepart")
IGNORED_PREFIXES = (".", "@", "~", "#")   # hidden files, NAS system folders (@eaDir), editor and lock files


@dataclass
class ScanResult:
    created: list[int] = field(default_factory=list)
    waiting: int = 0        # seen, but still changing or too recent
    known: int = 0          # already turned into a job earlier
    error: str | None = None


def prepare_folder(raw: str, roots: list[Path]) -> str:
    """Check the folder to watch is inside the media directories; create it if only its last level is missing."""
    raw = raw.strip()
    try:
        return str(validate_media_path(raw, roots))
    except InvalidSource:
        target = Path(raw)
        if target.name in ("", ".", "..") or not target.parent.is_dir():
            raise InvalidSource("La carpeta no existe o está fuera de las carpetas de medios permitidas") from None
        parent = validate_media_path(str(target.parent), roots)   # refuses a parent outside the roots
        (parent / target.name).mkdir(exist_ok=True)
        return str(validate_media_path(str(parent / target.name), roots))


def _signature(entry: Path) -> tuple[int, int] | None:
    """(total size, newest modification time in seconds) of a file or of everything inside a folder."""
    try:
        if entry.is_file():
            return entry.stat().st_size, int(entry.stat().st_mtime)
        files = [p for p in entry.rglob("*") if p.is_file()]
        if not files:
            return None
        return content_size(entry), int(max(p.stat().st_mtime for p in files))
    except OSError:
        return None


def _ignored(entry: Path) -> bool:
    name = entry.name.lower()
    if name.startswith(IGNORED_PREFIXES) or name.endswith(PARTIAL_SUFFIXES) or entry.is_symlink():
        return True   # symlinks could point out of the media folders
    if entry.is_file():
        return entry.suffix.lower() not in VIDEO_EXTENSIONS and analyze(entry) is None   # videos and games (ROMs, images, archives of them) are releases
    return entry.is_dir() and not list_videos(entry) and not _is_game_folder(entry)


def _is_game_folder(entry: Path) -> bool:
    try:
        names: list[str] = []
        for p in entry.rglob("*"):
            if p.is_file():
                names.append(p.relative_to(entry).as_posix())
                if len(names) >= 400:
                    break
        return analyze(entry, names) is not None
    except OSError:
        return False


class Watcher:
    def __init__(self) -> None:
        self._last_size: dict[str, int] = {}   # what each entry weighed at the previous scan
        self.status: dict = {"watching": False, "last_scan": None, "created_total": 0, "waiting": 0, "error": None}

    def forget(self) -> int:
        """Drop the memory of what was already queued, so everything in the folder is picked up again."""
        with session_scope() as db:
            removed = affected(db.execute(delete(WatchSeen).where(WatchSeen.path.not_like("qbit:%"))))   # qBittorrent imports have their own memory
        self._last_size.clear()
        return removed

    def scan(self, cfg: AppSettings, roots: list[Path], *, now: float | None = None) -> ScanResult:
        now = time.time() if now is None else now
        result = ScanResult()
        self.status.update(watching=cfg.watch_enabled)
        if not cfg.watch_enabled:
            self.status.update(error=None, waiting=0)
            return result
        try:
            folder, trackers, owner = self._setup(cfg, roots)
        except InvalidSource as exc:
            result.error = str(exc)
            self.status.update(error=result.error, last_scan=utcnow().isoformat(), waiting=0)
            return result

        with session_scope() as db:
            seen = {row.path: (row.size, row.mtime) for row in db.scalars(select(WatchSeen))}
        present: set[str] = set()
        for entry in sorted(folder.iterdir()):
            if _ignored(entry):
                continue
            key = str(entry)
            present.add(key)
            signature = _signature(entry)
            if signature is None:
                continue
            size, newest = signature
            unchanged = self._last_size.get(key, size) == size
            self._last_size[key] = size
            if now - newest < SETTLE_SECONDS or not unchanged:
                result.waiting += 1
                continue
            if seen.get(key) == (size, newest):
                result.known += 1
                continue
            job_id = self._queue(entry, size, newest, trackers, owner, cfg, roots)
            if job_id is not None:
                result.created.append(job_id)

        for gone in set(self._last_size) - present:
            del self._last_size[gone]
        self.status.update(
            error=None, waiting=result.waiting, last_scan=utcnow().isoformat(),
            created_total=self.status["created_total"] + len(result.created),
        )
        return result

    def _setup(self, cfg: AppSettings, roots: list[Path]) -> tuple[Path, list[str], int]:
        if not cfg.watch_dir.strip():
            raise InvalidSource("Indica la carpeta vigilada")
        try:
            folder = validate_media_path(cfg.watch_dir, roots)
        except InvalidSource:
            raise InvalidSource("La carpeta vigilada no existe o está fuera de las carpetas de medios permitidas") from None
        if not folder.is_dir():
            raise InvalidSource("La carpeta vigilada no es una carpeta")
        wanted = cfg.watch_trackers or cfg.default_trackers
        trackers = [name for name in wanted if cfg.tracker(name)]
        if not trackers:
            raise InvalidSource("Elige los trackers de la carpeta vigilada (o marca trackers por defecto)")
        with session_scope() as db:
            owner = db.scalar(select(User.id).where(User.role == Role.ADMIN.value).order_by(User.id))
        if owner is None:
            raise InvalidSource("No hay ningún administrador al que asignar los trabajos")
        return folder, trackers, owner

    def _queue(
        self, entry: Path, size: int, newest: int, trackers: list[str], owner: int, cfg: AppSettings, roots: list[Path]
    ) -> int | None:
        try:
            source = str(validate_media_path(str(entry), roots))   # same rule as a path typed in the new-job form
        except InvalidSource:
            return None
        job_id = jobs.new_job(
            created_by=owner, source=source, trackers=trackers, anonymous=cfg.watch_anonymous,
            dry_run=cfg.watch_dry_run, review=True,   # always review: the watcher never uploads unattended
            note=f"Detectado en la carpeta vigilada: {entry.name}",
        )
        with session_scope() as db:
            db.merge(WatchSeen(path=str(entry), size=size, mtime=newest, job_id=job_id))
        return job_id
