from __future__ import annotations

import asyncio
import itertools
import logging
from pathlib import Path

import httpx

from app import arr_jobs, audit, jobs, notify, push, qbit_import, romm_jobs, sessions
from app.backup import is_due, make_backup
from app.cleanup import purge_old_jobs
from app.config import Settings
from app.limits import StageLimit
from app.orm import JobStatus, utcnow
from app.settings_store import AppSettings, load_settings
from app.uploader.games import VARIANT_LABELS
from app.uploader.igdb import IgdbClient
from app.uploader.imagehost import FallbackHost, build_image_host
from app.uploader.models import MediaKind, Release
from app.uploader.pipeline import UploadPipeline
from app.uploader.retry import Cancelled, interruptible_sleep
from app.uploader.tmdb import TmdbClient
from app.uploader.trackers.base import Tracker
from app.uploader.trackers.unit3d import Unit3dTracker
from app.uploadfiles import FOLDER as UPLOADS
from app.uploadfiles import sweep_stale_parts
from app.watcher import ScanResult, Watcher

log = logging.getLogger(__name__)


class JobRunner:
    """Runs jobs in background tasks. Progress lives in the DB, so a restart resumes them."""

    def __init__(self, settings: Settings):
        self.settings = settings
        # (-priority, sequence, job id): higher priority first, first come first served within a priority
        self._queue: asyncio.PriorityQueue[tuple[int, int, int]] = asyncio.PriorityQueue()
        self._seq = itertools.count()
        self._latest: dict[int, int] = {}            # job id -> sequence of its live queue entry; older entries are stale
        self._active: set[int] = set()               # jobs a worker is processing right now
        self._running = asyncio.Event()              # cleared while the queue is paused
        self._running.set()
        self._uploads = StageLimit()
        self._tasks: list[asyncio.Task] = []
        self._background: set[asyncio.Task] = set()  # notifications in flight; keeps them from being collected
        self._sleep = asyncio.sleep                  # what retries wait with; tests replace it so no real time passes
        self.watcher = Watcher()
        self.qbit_status: dict = {"importing": False, "last_scan": None, "created_total": 0, "waiting": 0, "skipped": [], "error": None}

    async def start(self) -> None:
        if load_settings().queue_paused:
            self._running.clear()
        sweep_stale_parts(self.settings.upload_root / UPLOADS)       # half-written browser uploads
        for job_id in jobs.unfinished_job_ids():
            self.enqueue(job_id)
        self._tasks = [asyncio.create_task(self._worker(i)) for i in range(self.settings.workers)]
        self._tasks.append(asyncio.create_task(self._janitor()))
        self._tasks.append(asyncio.create_task(self._watch_loop()))
        self._tasks.append(asyncio.create_task(self._qbit_loop()))

    async def scan_watched_folder(self) -> ScanResult:
        """One pass over the watched folder; the jobs it creates are queued here, on the event loop."""
        result = await asyncio.to_thread(self.watcher.scan, load_settings(), self.settings.allowed_roots)
        for job_id in result.created:
            self.enqueue(job_id)
        return result

    async def scan_qbit_import(self) -> qbit_import.ImportResult:
        """One pass over the qBittorrent import category; the jobs it creates are queued here, on the event loop."""
        cfg = load_settings()
        self.qbit_status.update(importing=cfg.qbit_import_enabled)
        if not cfg.qbit_import_enabled:
            self.qbit_status.update(error=None, waiting=0, skipped=[])
            return qbit_import.ImportResult()
        result = await asyncio.to_thread(qbit_import.import_completed, cfg, self.settings.allowed_roots)
        for job_id in result.created:
            self.enqueue(job_id)
        self.qbit_status.update(
            error=result.error, waiting=result.waiting, skipped=result.skipped, last_scan=utcnow().isoformat(),
            created_total=self.qbit_status["created_total"] + len(result.created),
        )
        return result

    async def _qbit_loop(self) -> None:
        while True:
            try:
                result = await self.scan_qbit_import()
                if result.created:
                    log.info("qBittorrent import queued %s job(s)", len(result.created))
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("qBittorrent import failed")      # try again next round; never take the app down
            await asyncio.sleep(60)

    async def _watch_loop(self) -> None:
        while True:
            try:
                result = await self.scan_watched_folder()
                if result.created:
                    log.info("watched folder queued %s job(s)", len(result.created))
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("watched folder scan failed")   # try again next round; never take the app down
            await asyncio.sleep(30)

    async def _janitor(self) -> None:
        """Once an hour, drop old finished jobs if Settings asks for it (off by default)."""
        while True:
            try:
                removed = purge_old_jobs(load_settings().job_retention_days, data_dir=self.settings.data_dir)
                if removed:
                    log.info("cleanup removed %s old finished job(s)", removed)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("job cleanup failed")  # try again next hour; never take the app down
            try:
                sessions.prune_expired()
                pruned = audit.prune()
                if pruned:
                    log.info("audit log: dropped %s entries older than %s days", pruned, audit.RETENTION_DAYS)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("audit log pruning failed")
            try:
                chosen = load_settings()
                if chosen.backup_enabled and is_due(self.settings.data_dir):
                    made = await asyncio.to_thread(make_backup, self.settings.data_dir, keep=chosen.backup_keep,
                                                   passphrase=chosen.backup_passphrase if chosen.backup_encrypt else None)
                    log.info("database backup %s (%s bytes)", made["name"], made["size"])
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("database backup failed")
            await asyncio.sleep(3600)

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()


    def enqueue(self, job_id: int) -> None:
        """Put a job in line. Queueing it again (a new priority, a retry) replaces its earlier place."""
        job = jobs.get_job(job_id)
        seq = next(self._seq)
        self._latest[job_id] = seq
        self._queue.put_nowait((-(job.priority if job else 0), seq, job_id))

    @property
    def paused(self) -> bool:
        return not self._running.is_set()

    def set_paused(self, paused: bool) -> None:
        """Stop (or resume) starting jobs. What is already running finishes; nothing is cancelled."""
        self._running.clear() if paused else self._running.set()

    def queue_state(self) -> dict:
        cfg = load_settings()
        return {
            "paused": self.paused, "waiting": len(self._latest),
            "limits": {"uploads": cfg.max_uploads},
            "active": {"uploads": self._uploads.active},
        }

    async def _worker(self, index: int) -> None:
        while True:
            await self._running.wait()
            entry = await self._queue.get()
            _, seq, job_id = entry
            try:
                if self.paused:                              # paused while this worker was waiting for work
                    self._queue.put_nowait(entry)
                    continue
                if self._latest.get(job_id) != seq:
                    continue                                 # a newer entry replaced this one
                del self._latest[job_id]
                if job_id in self._active:
                    continue                                 # already running in another worker: never twice at once
                self._active.add(job_id)
                try:
                    await self.process(job_id)
                finally:
                    self._active.discard(job_id)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # last-resort guard: a bug must not kill the worker
                log.exception("worker %s crashed on job %s", index, job_id)
                self._fail(job_id, f"Error interno: {type(exc).__name__}: {exc}")
            finally:
                self._queue.task_done()

    # -- state helpers ---------------------------------------------------------------------

    def _fail(self, job_id: int, message: str) -> None:
        jobs.add_event(job_id, message, level="error")
        jobs.update_job(job_id, status=JobStatus.FAILED.value, error=message)
        self._notify(job_id, "failed", error=message)

    def _notify(self, job_id: int, kind: notify.Kind, **detail: str) -> None:
        """Send a Telegram message in the background; the job never waits for it or fails because of it."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # no running loop (only possible outside the workers)
            return
        for send in (self._send_notification, self._send_push):
            task = loop.create_task(send(job_id, kind, detail))
            self._background.add(task)
            task.add_done_callback(self._background.discard)

    async def _send_notification(self, job_id: int, kind: notify.Kind, detail: dict) -> None:
        try:
            config = load_settings().telegram
            if not config.ready or not getattr(config, f"notify_{kind}"):
                return
            job = jobs.get_job(job_id)
            if job is None:
                return
            client = notify.TelegramClient(config.bot_token)
            try:
                data = jobs.job_to_dict(job)
                rows = notify.notification_rows(kind, data) if config.interactive else None
                await client.send(config.chat_id, notify.message(kind, data, config.link_base_url, detail), rows=rows)
            finally:
                await client.aclose()
        except Exception as exc:  # TelegramError never contains the token; others are only logged by type
            text = str(exc) if isinstance(exc, notify.TelegramError) else type(exc).__name__
            log.warning("telegram notification failed: %s", text)
            jobs.add_event(job_id, f"No se pudo enviar el aviso de Telegram: {text}", level="warn")

    async def _tell_arr(self, job_id: int) -> None:
        """Radarr/Sonarr hear about the title once it is settled (reviewed or matched) and its files are on disk. Never blocks or fails the job."""
        try:
            await arr_jobs.add_job(job_id)
        except arr_jobs.ArrError as exc:
            jobs.add_event(job_id, f"No se pudo avisar a Radarr/Sonarr: {exc}", level="warn", stage="arr")
        except Exception as exc:
            log.warning("telling Radarr/Sonarr failed: %s", type(exc).__name__)

    async def _move_game(self, job_id: int, path: Path, info, *, track: bool = True) -> Path | None:
        """Like Radarr's move: before it is prepared the game goes into RomM's library and the release is prepared from there. If that
        cannot be done the file stays where it is and the job goes on."""
        app = load_settings()
        job = jobs.get_job(job_id)
        if job is None or job.dry_run or job.in_library or app.romm is None:
            return None
        if not app.romm.ready:
            jobs.add_event(job_id, "RomM no está configurado del todo (falta la dirección, el token o la carpeta de la biblioteca): no se añade", level="warn", stage="arr")
            return None
        if not (app.romm.auto_add and app.romm.move_to_library):
            jobs.add_event(job_id, "RomM: el movimiento automático está desactivado en Ajustes; el juego no se mueve", stage="arr")
            return None
        try:
            result = await romm_jobs.place(job_id, path, info.platform, move=True)
        except romm_jobs.RommError as exc:
            jobs.add_event(job_id, f"No se pudo mover a RomM (el archivo se queda donde está): {exc}", level="warn", stage="arr")
            return None
        except Exception as exc:
            log.warning("moving to RomM failed: %s", type(exc).__name__)
            return None
        if not result["moved"]:
            return None
        if track:                                          # one game of a pack leaves the pack's folder: the job keeps pointing at the pack
            jobs.update_job(job_id, output_path=result["path"])
        return Path(result["path"])

    async def _tell_romm(self, job_id: int) -> None:
        """A game goes into RomM's library when its upload starts. Never blocks or fails the job."""
        try:
            await romm_jobs.add_job(job_id)
        except romm_jobs.RommError as exc:
            jobs.add_event(job_id, f"No se pudo añadir a RomM: {exc}", level="warn", stage="arr")
        except Exception as exc:
            log.warning("adding to RomM failed: %s", type(exc).__name__)

    def _background_task(self, coro) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _send_push(self, job_id: int, kind: notify.Kind, detail: dict) -> None:
        try:
            await push.notify_job(job_id, kind, detail)
        except Exception as exc:                      # a push failure never touches the job
            log.warning("web push notification failed: %s", type(exc).__name__)

    def _cancelled(self, job_id: int) -> bool:
        job = jobs.get_job(job_id)
        return bool(job and job.cancel_requested)

    def _finish_cancelled(self, job_id: int) -> None:
        jobs.add_event(job_id, "Cancelado", level="warn")
        jobs.update_job(job_id, status=JobStatus.CANCELLED.value)

    async def _pause(self, job_id: int, seconds: float) -> None:
        await self._wait_to_retry(job_id, seconds)

    async def _wait_to_retry(self, job_id: int, seconds: float) -> bool:
        """The pause between two attempts; a cancel during it is noticed within a second and ends the wait."""
        if await interruptible_sleep(seconds, lambda: self._cancelled(job_id), sleep=self._sleep):
            raise Cancelled
        return False

    # -- the state machine -------------------------------------------------------------------

    async def process(self, job_id: int) -> None:
        while True:
            job = jobs.get_job(job_id)
            if job is None or JobStatus(job.status).finished or job.status == JobStatus.AWAITING_REVIEW.value:
                return
            if job.cancel_requested:
                self._finish_cancelled(job_id)
                return
            stage = {"prepare": self._prepare, "publish": self._publish}.get(job.stage)
            if stage is None:
                self._fail(job_id, f"Etapa desconocida: {job.stage!r}")
                return
            if job.stage != "publish":
                if not await stage(job_id):
                    return
                continue

            def say_waiting(n: int) -> None:
                jobs.add_event(job_id, f"Esperando turno: ya hay {n} subidas a la vez (máximo configurado)", stage="publish")

            async with self._uploads.hold(lambda: load_settings().max_uploads, on_wait=say_waiting):
                if self._cancelled(job_id):
                    self._finish_cancelled(job_id)
                    return
                if not await stage(job_id):
                    return

    def _pipeline(self, job, app: AppSettings, *, with_images: bool) -> UploadPipeline:
        job_id = job.id
        client = httpx.AsyncClient(timeout=30)
        tmdb = TmdbClient(app.tmdb_api_key, client=client) if app.tmdb_api_key else None
        igdb = IgdbClient(app.igdb_client_id, app.igdb_client_secret, client=client) if app.igdb_client_id and app.igdb_client_secret else None
        hosts = [build_image_host(h.kind, h.api_key, client=client) for h in app.image_hosts]
        host = FallbackHost(hosts) if with_images and hosts else None
        return UploadPipeline(
            work_dir=self.settings.data_dir / "work" / jobs.job_tag(job),
            tmdb=tmdb,
            igdb=igdb,
            image_host=host,
            qbit=app.qbit,
            screenshots=app.screenshots,
            screenshot_width=app.screenshot_width,
            tonemap=app.screenshot_tonemap,
            optimize=app.screenshot_optimize,
            add_trailer=app.add_trailer,
            retries=app.tracker_retries,
            retry_delay=app.tracker_retry_delay,
            sleep=lambda seconds: self._pause(job_id, seconds),
            progress=lambda stage, msg: jobs.add_event(job_id, msg, stage=stage),
            game_hook=lambda content, info, track=True: self._move_game(job_id, content, info, track=track),
            rename_hook=None if job.in_library else lambda content, meta, track=True: arr_jobs.rename_files(
                job_id, is_movie=meta.kind is MediaKind.MOVIE, tmdb_id=int(meta.tmdb_id or 0), title=meta.title, path=content,
                season=meta.season, episode=meta.episode, track=track),
        )

    async def _prepare(self, job_id: int) -> bool:
        job = jobs.get_job(job_id)
        assert job is not None and job.output_path
        jobs.update_job(job_id, status=JobStatus.PROCESSING.value, progress=0)
        app = load_settings()
        pipeline = self._pipeline(job, app, with_images=not job.dry_run)
        try:
            pick = (MediaKind(job.tmdb_pick["kind"]), int(job.tmdb_pick["tmdb_id"])) if job.tmdb_pick else None
            release = await pipeline.prepare(Path(job.output_path), pick)
        except arr_jobs.ArrError as exc:                    # the program was asked to rename the files and could not: nothing goes out with the old names
            self._fail(job_id, f"No se subió nada: no se pudo renombrar con Radarr/Sonarr ({exc})")
            return False
        except Exception as exc:
            self._fail(job_id, f"Error al preparar el release: {type(exc).__name__}: {exc}")
            return False
        finally:
            await pipeline.aclose()
        jobs.add_event(job_id, f"Release preparado: {release.name}", stage="prepare")
        left_out = [v for v in release.meta.variants if v in app.game_variants_skip] if release.meta.kind is MediaKind.GAME and not release.meta.is_pack else []
        if left_out:
            labels = ", ".join(VARIANT_LABELS.get(v, v) for v in left_out)
            jobs.add_event(job_id, f"Variante descartada ({labels}): no se sube a los trackers. Ya está en RomM si estaba activado; «Reintentar» la sube de todos modos", level="warn", stage="prepare")
            jobs.update_job(job_id, status=JobStatus.DISCARDED.value, release=release.model_dump(mode="json"), stage="publish", progress=100, error=None)
            return False
        if release.meta.kind is MediaKind.GAME:
            job = jobs.get_job(job_id) or job
            without = [n for n in job.trackers if (cfg := app.effective_tracker(n)) is not None and not cfg.accepts_games()]
            if without:
                kept = [n for n in job.trackers if n not in without]
                jobs.add_event(job_id, f"Es un juego: se quitan los trackers que no lo admiten ({', '.join(without)})", level="warn", stage="prepare")
                if not kept:
                    self._fail(job_id, "Ninguno de los trackers elegidos admite juegos: márcalo en Ajustes → Trackers → Editar")
                    return False
                jobs.update_job(job_id, trackers=kept)
        fields = {"release": release.model_dump(mode="json"), "stage": "publish", "progress": 100}
        game = release.meta.kind is MediaKind.GAME
        if release.meta.is_pack:
            unmatched = False                               # a pack has no TMDb / IGDB entry of its own
            fields["output_path"] = str(release.path)       # where it is now (a staging folder when its titles went into a library)
        elif game:
            unmatched = bool(app.igdb_client_id and app.igdb_client_secret) and release.meta.igdb_id is None
        else:
            unmatched = bool(app.tmdb_api_key) and release.meta.tmdb_id is None
        if unmatched:
            jobs.add_event(
                job_id, "Sin coincidencia en " + ("IGDB: elige el juego" if game else "TMDb: elige la ficha") + " en la revisión antes de subir",
                level="warn", stage="prepare",
            )
        flagged = release.warnings        # e.g. episodes missing from a season pack
        if job.review or unmatched or flagged:  # never upload unattended with empty TMDb data or an incomplete pack
            jobs.update_job(job_id, status=JobStatus.AWAITING_REVIEW.value, **fields)
            jobs.add_event(job_id, "Esperando revisión" + (": hay avisos sobre el release" if flagged and not job.review else ""), stage="prepare")
            warning = ("Sin coincidencia en " + ("IGDB" if game else "TMDb") + ": indica el ID antes de subir") if unmatched else (flagged[0] if flagged else "")
            self._notify(job_id, "review", **({"warning": warning} if warning else {}))
            return False
        jobs.update_job(job_id, **fields)
        return True

    async def _already_there(self, job, app: AppSettings) -> dict[str, str | None]:
        """Trackers (not yet uploaded to) that already have this title: the movie, or the season / episode of a series, each with the link
        of the existing upload (None when the tracker gave none). Only clear-cut releases are checked; a tracker that cannot be asked counts
        as not having it, so the upload goes on."""
        meta = Release.model_validate(job.release).meta
        tmdb_id = meta.tmdb_id
        if job.force_upload or not tmdb_id or (job.series_mode or "auto") != "auto":
            return {}
        tv = meta.kind is not MediaKind.MOVIE
        if tv and (meta.season is None or meta.season_end not in (None, meta.season) or len(meta.episodes) > 1):
            return {}                                            # complete series, multi-season packs, multi-episode files: not a plain match
        done = {r["tracker"] for r in job.results or [] if r.get("ok")}

        async def has(name: str) -> tuple[bool, str | None]:
            cfg = app.effective_tracker(name)
            if cfg is None:
                return False, None
            tracker = Unit3dTracker(cfg)
            try:
                items = await tracker.lookup(tmdb_id, meta.season if tv else None)
            except (httpx.HTTPError, ValueError):
                return False, None
            finally:
                await tracker.aclose()
            if tv:
                wanted = meta.episode or 0                       # UNIT3D reads episode 0 as "the whole season"
                items = [item for item in items if (item.get("episode") or 0) == wanted]
            # the page of the movie / series on the tracker (UNIT3D's "similar" page), not of one torrent
            category = cfg.category_ids.get("tv" if tv else "movie")
            page = f"{cfg.base_url.rstrip('/')}/torrents/similar/{category}.{tmdb_id}" if category else None
            return bool(items), page or next((str(i["link"]) for i in items if i.get("link")), None)

        names = [n for n in dict.fromkeys(job.trackers) if n not in done]
        found = await asyncio.gather(*(has(n) for n in names))
        return {n: link for n, (there, link) in zip(names, found, strict=True) if there}

    async def _publish(self, job_id: int) -> bool:
        job = jobs.get_job(job_id)
        assert job is not None and job.release
        app = load_settings()
        existing: dict[str, str | None] = {}
        if not job.dry_run:
            existing = await self._already_there(job, app)
        skip = set(existing)
        if skip:
            jobs.add_event(job_id, "Ya está en el tracker, no se sube: " + ", ".join(
                f"{n} ({existing[n]})" if existing[n] else n for n in sorted(skip)), level="warn", stage="publish")
            uploaded = {r["tracker"] for r in job.results or [] if r.get("ok")}
            if not [n for n in job.trackers if n not in skip and n not in uploaded]:
                # `existing` marks a result that is not an upload of ours: the title was already there (see statistics.py)
                found = [{"tracker": n, "ok": False, "url": existing[n], "torrent_id": None, "error": None, "existing": True} for n in sorted(skip)]
                jobs.update_job(job_id, status=JobStatus.ALREADY_ON_TRACKER.value, progress=100, error=None,
                                results=[*(r for r in job.results or [] if r.get("ok")), *found])
                return False
        jobs.update_job(job_id, status=JobStatus.UPLOADING.value, progress=0)
        game = (job.release.get("meta") or {}).get("kind") == "game"      # Radarr and Sonarr know nothing about games
        program = None if game else (app.radarr if (job.release.get("meta") or {}).get("kind") == "movie" else app.sonarr)
        renaming = bool(program and program.ready and program.rename_before_upload)
        pack = bool((job.release.get("meta") or {}).get("is_pack"))     # each title of a pack was placed in its library when it was prepared
        if job.in_library:
            pass                                            # it came from the library tab: Radarr/Sonarr/RomM already have it, nothing to rename or add
        elif pack:
            if not job.dry_run and not renaming:            # with renaming on, Radarr already has each movie from the preparation
                if game and app.romm and app.romm.ready and app.romm.auto_add and not app.romm.move_to_library:
                    self._background_task(self._tell_romm(job_id))
                elif not game and app.arr_auto_add:
                    self._background_task(self._tell_arr(job_id))
        elif renaming and job.dry_run:
            pass                                            # a dry run never renames (rename_files says so in the log)
        elif renaming:
            # before anything is uploaded the files get their proper names; if that cannot be done nothing is uploaded with bad ones
            try:
                await arr_jobs.rename_job(job_id)
            except arr_jobs.ArrError as exc:
                self._fail(job_id, f"No se subió nada: no se pudo renombrar con Radarr/Sonarr ({exc})")
                return False
            job = jobs.get_job(job_id)                      # the path and the release now carry the new names
            assert job is not None and job.release
        elif app.arr_auto_add and not job.dry_run and not game:
            self._background_task(self._tell_arr(job_id))
        elif game and app.romm and app.romm.ready and app.romm.auto_add and not job.dry_run:
            if not app.romm.move_to_library:                  # with "move" the file already went into the library before the review
                self._background_task(self._tell_romm(job_id))
        # A retry only redoes what did not work: trackers with an OK result from an earlier run are kept.
        kept = [r for r in (job.results or []) if r.get("ok") and r.get("tracker") in job.trackers]
        already = {r["tracker"] for r in kept}
        trackers: list[Tracker] = []
        missing: list[str] = []
        for name in job.trackers:
            if name in already or name in skip:
                continue
            cfg = app.effective_tracker(name)
            (trackers.append(Unit3dTracker(cfg)) if cfg else missing.append(name))
        for name in missing:
            jobs.add_event(job_id, f"El tracker {name} no está configurado; se omite", level="warn", stage="publish")
        if already:
            jobs.add_event(job_id, f"Ya subido, no se repite: {', '.join(sorted(already))}", stage="publish")
        if not trackers and not kept:
            self._fail(job_id, "Ninguno de los trackers elegidos está configurado")
            return False
        if not trackers:  # everything had already worked
            jobs.update_job(job_id, status=JobStatus.DONE.value, progress=100)
            return False

        pipeline = self._pipeline(job, app, with_images=False)
        release = Release.model_validate(job.release)
        try:
            results = await pipeline.publish(release, trackers, anonymous=job.anonymous, dry_run=job.dry_run,
                                              series_mode=job.series_mode or "auto")
        finally:
            await pipeline.aclose()
            await asyncio.gather(*(t.aclose() for t in trackers))
        interrupted = pipeline.cancelled
        for r in results:
            jobs.add_event(
                job_id, f"{r.tracker}: {'OK ' + (r.url or '') if r.ok else 'FALLÓ ' + (r.error or '')}",
                level="info" if r.ok else "error", stage="publish",
            )
        order = {name: i for i, name in enumerate(job.trackers)}
        dumped = sorted([*kept, *(r.model_dump(mode="json") for r in results)], key=lambda r: order.get(r["tracker"], 99))
        audit.record("job.upload", target=f"#{job_id}", detail="; ".join(
            f"{r.tracker}: {'OK ' + (r.url or '') if r.ok else 'FALLÓ'}" for r in results) + (" (dry-run)" if job.dry_run else ""))
        if any(r["ok"] for r in dumped):
            jobs.update_job(job_id, status=JobStatus.DONE.value, results=dumped, progress=100, error=None, adding=None)
            self._notify(job_id, "done")
        elif interrupted:
            jobs.update_job(job_id, results=dumped)
            self._finish_cancelled(job_id)
        else:
            errors = "; ".join(f"{r.tracker}: {r.error}" for r in results)
            jobs.update_job(job_id, status=JobStatus.FAILED.value, results=dumped, error=errors)
            self._notify(job_id, "failed", error=errors)
        return False
