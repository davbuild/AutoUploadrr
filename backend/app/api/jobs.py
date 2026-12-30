from __future__ import annotations

import asyncio
import json
import re
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import ColumnElement, String, cast, func, or_, select

from app import audit
from app import jobs as jobs_db
from app.api.deps import current_user, get_runner
from app.api.limits import limited
from app.config import get_settings
from app.db import session_scope
from app.guards import InvalidSource, validate_media_path
from app.orm import Job, JobStatus, Role, User
from app.pathmaps import translate
from app.runner import JobRunner
from app.settings_store import load_settings
from app.uploader import collection
from app.uploader.description import MAX_DESCRIPTION

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


class TmdbPick(BaseModel):
    tmdb_id: int = Field(gt=0)
    kind: Literal["movie", "tv"]


class NewJob(BaseModel):
    source: str = Field(min_length=1, max_length=2048)
    trackers: list[str] = Field(default_factory=list)      # none: the default trackers of the settings
    anonymous: bool = False
    dry_run: bool = False
    review: bool = True
    # A series: one pack, one torrent per season, or one per episode. A folder of several movies or games: "pack" is one torrent with all of
    # them, "separate" one job (and torrent) for each. "auto" keeps a folder of several movies or games as a pack.
    series_mode: Literal["auto", "pack", "seasons", "episodes", "separate"] = "auto"
    # Create it even though a job with the same source already exists.
    allow_duplicate: bool = False
    # The TMDb title, chosen up front: used as is instead of searching by the file name.
    tmdb: TmdbPick | None = None
    # The file is already in Radarr/Sonarr/RomM (chosen from a tracker's library tab): they are not asked to rename, add or move it.
    in_library: bool = False


def _live_jobs_of(source: str) -> list[Job]:
    """Jobs on this source that still count: a failed or cancelled one does not stop it from being tried again."""
    with session_scope() as s:
        rows = list(s.scalars(select(Job).where(
            Job.source == source, Job.status.notin_([JobStatus.FAILED.value, JobStatus.CANCELLED.value])).order_by(Job.id)))
        s.expunge_all()
    return rows


def _check_descriptions(value: dict[str, str | None] | None) -> dict[str, str | None] | None:
    if value is None:
        return None
    if len(value) > 30:
        raise ValueError("demasiados trackers")
    for tracker, text in value.items():
        if len(tracker) > 40 or (text is not None and len(text) > MAX_DESCRIPTION):
            raise ValueError(f"la descripción de {tracker[:40]!r} es demasiado larga")
    return value


class Approval(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=300)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)  # "" clears to empty text
    # Own text per tracker: {"EMU": "…"} sets it, {"EMU": null} goes back to the shared description.
    descriptions: dict[str, str | None] | None = None
    # Upload only to these trackers (a subset of the job's); the rest are dropped from the job. None keeps them all.
    trackers: list[str] | None = Field(default=None, max_length=20)

    _descriptions = field_validator("descriptions")(_check_descriptions)


class PreviewBody(BaseModel):
    """A draft to render without saving it: same fields as an approval."""

    name: str | None = Field(default=None, min_length=3, max_length=300)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    descriptions: dict[str, str | None] | None = None

    _descriptions = field_validator("descriptions")(_check_descriptions)


def merged_overrides(current: dict[str, str], draft: dict[str, str | None] | None, trackers: list[str]) -> dict[str, str]:
    """Apply a draft to the saved per-tracker texts. Unknown trackers are refused; null removes an entry."""
    merged = dict(current)
    for tracker, text in (draft or {}).items():
        if tracker not in trackers:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{tracker!r} no es uno de los trackers de este trabajo")
        if text is None:
            merged.pop(tracker, None)
        else:
            merged[tracker] = text
    return {t: v for t, v in merged.items() if t in trackers}


def owned_job(job_id: int, user: User) -> Job:
    job = jobs_db.get_job(job_id)
    if job is None or (user.role != Role.ADMIN.value and job.created_by != user.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe ese trabajo")
    return job


def _create_separate(body: NewJob, request: Request, user: User, runner: JobRunner, found: collection.Collection, trackers: list[str]) -> dict:
    """A folder of several movies or games asked to go up one by one: each title becomes a job of its own (so each goes through Radarr / RomM and
    the review by itself). Returns the first, with the ids of all of them under "children"."""
    settings = get_settings()
    try:
        sources = [str(validate_media_path(str(item), settings.allowed_roots)) for item in found.items]
    except InvalidSource as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if not body.allow_duplicate:
        for source in sources:
            if _live_jobs_of(source):
                raise HTTPException(status.HTTP_409_CONFLICT, f"Ya existe un trabajo con este origen: {Path(source).name}")
    ids = [jobs_db.new_job(created_by=user.id, source=source, trackers=trackers, anonymous=body.anonymous, dry_run=body.dry_run,
                           review=body.review, in_library=body.in_library, note=f"Trabajo creado: un título de «{Path(body.source.strip()).name}», cada uno por separado")
           for source in sources]
    for job_id in ids:
        runner.enqueue(job_id)
    audit.record("job.create", request=request, target=f"#{ids[0]}", detail=f"{body.source.strip()[:200]} → {len(ids)} trabajos por separado")
    return {**jobs_db.job_dict(ids[0]), "children": ids}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_job(body: NewJob, request: Request, user: User = Depends(current_user), runner: JobRunner = Depends(get_runner),
               _rate: None = Depends(limited("job-create", 600, 60))) -> dict:
    settings = get_settings()
    source = body.source.strip()
    try:
        source = str(validate_media_path(source, settings.allowed_roots))
    except InvalidSource as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    stored = load_settings()
    trackers = body.trackers or list(stored.default_trackers)
    if not trackers:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Elige al menos un tracker (o marca uno por defecto en Ajustes)")
    configured = {t.name for t in stored.trackers}
    unknown = [t for t in trackers if t not in configured]
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Trackers desconocidos: {', '.join(unknown)}")

    if not body.allow_duplicate:
        twin = next(iter(_live_jobs_of(source)), None)
        if twin is not None:
            seen = f" (#{twin.id}, {twin.status})" if user.role == Role.ADMIN.value or twin.created_by == user.id else ""
            raise HTTPException(status.HTTP_409_CONFLICT, f"Ya existe un trabajo con este origen{seen}")

    if body.series_mode == "separate":
        found = collection.detect(Path(source))
        if found is not None:
            return _create_separate(body, request, user, runner, found, trackers)

    job_id = jobs_db.new_job(
        created_by=user.id, source=source, trackers=trackers,
        anonymous=body.anonymous, dry_run=body.dry_run, review=body.review, series_mode=body.series_mode,
        tmdb_pick=body.tmdb.model_dump() if body.tmdb else None,
        in_library=body.in_library,
    )
    runner.enqueue(job_id)
    audit.record("job.create", request=request, target=f"#{job_id}", detail=f"{source[:200]} → {', '.join(trackers)}")
    return jobs_db.job_dict(job_id)


def _listing_filters(user: User, status_filter: str | None, q: str | None) -> list:
    conditions: list[ColumnElement[bool]] = []
    if user.role != Role.ADMIN.value:
        conditions.append(Job.created_by == user.id)
    if status_filter:
        conditions.append(Job.status == status_filter)
    term = (q or "").strip()
    if term:
        # % and _ typed by the user are plain characters here, not LIKE wildcards
        like = "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        clauses: list[ColumnElement[bool]] = [Job.source.ilike(like, escape="\\"), cast(Job.release, String).ilike(like, escape="\\")]
        if term.lstrip("#").isdigit():
            clauses.append(Job.id == int(term.lstrip("#")))
        conditions.append(or_(*clauses))
    return conditions


@router.get("/options")
def job_options(_: User = Depends(current_user)) -> dict:
    """What a new job can be sent to (names only, no keys) and which of them are used when none is chosen."""
    s = load_settings()
    names = [t.name for t in s.trackers]
    return {"trackers": names, "default_trackers": [n for n in s.default_trackers if n in names]}


@router.get("/duplicates")
def find_duplicates(user: User = Depends(current_user)) -> list[dict]:
    """Groups of jobs with the same source (failed and cancelled ones do not count). Oldest first in each group: that one is the one to keep."""
    with session_scope() as s:
        query = select(Job).where(Job.status.notin_([JobStatus.FAILED.value, JobStatus.CANCELLED.value])).order_by(Job.id)
        if user.role != Role.ADMIN.value:
            query = query.where(Job.created_by == user.id)
        groups: dict[str, list[dict]] = {}
        for job in s.scalars(query):
            groups.setdefault(job.source, []).append(
                {"id": job.id, "status": job.status, "title": ((job.release or {}).get("meta") or {}).get("title"),
                 "created_at": job.created_at.isoformat()})
    return [{"source": source, "jobs": rows} for source, rows in groups.items() if len(rows) > 1]


@router.get("")
def list_jobs(
    response: Response,
    user: User = Depends(current_user),
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, max_length=200, description="text in the source, release name or title; or a job number"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    """Newest first. The number of jobs matching the filters (ignoring paging) is in X-Total-Count."""
    conditions = _listing_filters(user, status_filter, q)
    with session_scope() as db:
        total = db.scalar(select(func.count()).select_from(Job).where(*conditions)) or 0
        rows = db.scalars(select(Job).where(*conditions).order_by(Job.id.desc()).limit(limit).offset(offset))
        response.headers["X-Total-Count"] = str(total)
        return [jobs_db.job_to_dict(j) for j in rows]


def _path_roots() -> list[Path]:
    """Where a job's files may be: the media folders, plus the libraries of Radarr and Sonarr (files are often moved there by hand or by them)."""
    settings = get_settings()
    stored = load_settings()
    roots = list(settings.allowed_roots)
    for cfg in (stored.radarr, stored.sonarr):
        if cfg and cfg.root_folder:
            try:
                root = Path(translate(cfg.root_folder, stored.hook_path_maps)).resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            if root not in roots:
                roots.append(root)
    return roots


@router.get("/paths")
def path_suggestions(q: str = Query("", max_length=1024), user: User = Depends(current_user)) -> dict:
    """Folders and files to complete a typed path with, only inside the allowed folders. An empty query lists the folders themselves."""
    roots = _path_roots()
    text = q.strip()
    if not text:
        return {"items": [{"path": str(r), "dir": True} for r in roots]}
    normal = text.replace("\\", "/")
    folder_text, _, prefix = normal.rpartition("/") if "/" in normal else ("", "", normal)
    typed = Path(folder_text or "/")
    items: list[dict] = [{"path": str(r), "dir": True} for r in roots if str(r).lower().startswith(text.lower())]
    try:
        folder = typed.resolve(strict=True)
        if folder.is_dir() and any(folder == r or r in folder.parents for r in roots):
            entries = [e for e in folder.iterdir() if not e.name.startswith(".") and e.name.lower().startswith(prefix.lower())]
            entries.sort(key=lambda e: (not e.is_dir(), e.name.lower()))
            items += [{"path": str(e), "dir": e.is_dir()} for e in entries[:60]]
    except OSError:
        pass
    return {"items": items[:60]}


class NewPath(BaseModel):
    path: str = Field(min_length=1, max_length=1024)


@router.put("/{job_id}/path")
def set_job_path(job_id: int, body: NewPath, request: Request, user: User = Depends(current_user)) -> dict:
    """Point a job at where its files are now (moved by hand, or by Radarr/Sonarr). Nothing is retried: that is a click after this."""
    job = owned_job(job_id, user)
    if job.status in {JobStatus.QUEUED.value, JobStatus.PROCESSING.value, JobStatus.UPLOADING.value}:
        raise HTTPException(status.HTTP_409_CONFLICT, "El trabajo está en marcha: espera a que termine o cancélalo")
    if not job.output_path:
        raise HTTPException(status.HTTP_409_CONFLICT, "El trabajo aún no tiene archivos")
    try:
        path = validate_media_path(body.path.strip(), _path_roots())
    except InvalidSource as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    fields: dict = {"output_path": str(path)}
    if job.release:
        fields["release"] = {**job.release, "path": str(path)}
    jobs_db.update_job(job_id, **fields)
    jobs_db.add_event(job_id, f"Ruta de los archivos cambiada a {path}", stage=job.stage)
    _audit("job.path", request, f"#{job_id}", str(path))
    return jobs_db.job_dict(job_id)


@router.get("/{job_id}")
def get_job(job_id: int, user: User = Depends(current_user)) -> dict:
    return jobs_db.job_to_dict(owned_job(job_id, user))


class PriorityBody(BaseModel):
    priority: Literal[-1, 0, 1]          # low, normal, high


class BatchBody(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=100)
    action: Literal["cancel", "retry", "delete", "priority", "approve"]
    priority: Literal[-1, 0, 1] | None = None


@router.post("/batch")
def batch(
    body: BatchBody, request: Request, user: User = Depends(current_user), runner: JobRunner = Depends(get_runner),
    _rate: None = Depends(limited("batch", 30, 60)),
) -> dict:
    """Do the same thing to several jobs. Each one follows exactly the rules of its own endpoint (ownership, state), so a job that
    cannot take the action is reported and skipped; the others still go ahead."""
    if body.action == "priority" and body.priority is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Indica la prioridad")
    results = []
    for job_id in dict.fromkeys(body.ids):                    # repeats count once
        try:
            if body.action == "cancel":
                cancel_job(job_id, request, user)
            elif body.action == "retry":
                retry_job(job_id, request, user=user, runner=runner)
            elif body.action == "delete":
                delete_job(job_id, request, user)
            elif body.action == "approve":
                approve_job(job_id, Approval(), request, user, runner)
            else:
                set_priority(job_id, PriorityBody(priority=body.priority if body.priority is not None else 0), user, runner)
            results.append({"id": job_id, "ok": True, "message": ""})
        except HTTPException as exc:
            results.append({"id": job_id, "ok": False, "message": str(exc.detail)})
    done = sum(1 for r in results if r["ok"])
    audit.record("job.batch", request=request, detail=f"{body.action}: {done} de {len(results)}")
    return {"results": results, "done": done, "failed": len(results) - done}


@router.put("/{job_id}/priority")
def set_priority(job_id: int, body: PriorityBody, user: User = Depends(current_user),
                 runner: JobRunner = Depends(get_runner)) -> dict:
    """Move a job up or down the queue. Only jobs that have not finished can change."""
    job = owned_job(job_id, user)
    if JobStatus(job.status).finished:
        raise HTTPException(status.HTTP_409_CONFLICT, "El trabajo ya ha terminado")
    jobs_db.update_job(job_id, priority=body.priority)
    label = {1: "alta", 0: "normal", -1: "baja"}[body.priority]
    jobs_db.add_event(job_id, f"Prioridad {label}", stage="queued")
    if job.status == JobStatus.QUEUED.value:
        runner.enqueue(job_id)            # takes its new place in line; the old entry is ignored
    return jobs_db.job_dict(job_id)


def _audit(action: str, request: Request | None, target: str, detail: str = "") -> None:
    """The Telegram bot has no request: its entries say so instead of naming a user."""
    audit.record(action, request=request, email="" if request else "Telegram", target=target, detail=detail)


@router.post("/{job_id}/cancel")
def cancel_job(job_id: int, request: Request, user: User = Depends(current_user)) -> dict:
    return do_cancel(owned_job(job_id, user), request)


def do_cancel(job: Job, request: Request | None = None) -> dict:
    job_id = job.id
    if JobStatus(job.status).finished:
        raise HTTPException(status.HTTP_409_CONFLICT, "El trabajo ya ha terminado")
    fields: dict = {"cancel_requested": True}
    if job.status in {JobStatus.QUEUED.value, JobStatus.AWAITING_REVIEW.value}:
        fields["status"] = JobStatus.CANCELLED.value  # nothing is running, finish it now
    jobs_db.update_job(job_id, **fields)
    jobs_db.add_event(job_id, "Cancelación solicitada", level="warn")
    _audit("job.cancel", request, f"#{job_id}")
    return jobs_db.job_dict(job_id)


class RetryBody(BaseModel):
    again: bool = False           # upload a completed job to every tracker once more, the ones that worked included


@router.post("/{job_id}/retry")
def retry_job(job_id: int, request: Request, body: RetryBody | None = None, user: User = Depends(current_user),
              runner: JobRunner = Depends(get_runner)) -> dict:
    return do_retry(owned_job(job_id, user), runner, request, again=bool(body and body.again))


def do_retry(job: Job, runner: JobRunner, request: Request | None = None, *, again: bool = False) -> dict:
    job_id = job.id
    if again:
        if job.status != JobStatus.DONE.value or not job.release:
            raise HTTPException(status.HTTP_409_CONFLICT, "Solo se puede volver a subir un trabajo completado")
        jobs_db.update_job(job_id, status=JobStatus.QUEUED.value, stage="publish", error=None, cancel_requested=False, progress=0, results=[])
        jobs_db.add_event(job_id, f"Volviendo a subir a todos los trackers: {', '.join(job.trackers)}", stage="publish")
        _audit("job.retry", request, f"#{job_id}", "subida de nuevo a todos")
        runner.enqueue(job_id)
        return jobs_db.job_dict(job_id)
    failed_trackers = [r["tracker"] for r in job.results or [] if not r.get("ok")]
    partial = job.status == JobStatus.DONE.value and bool(failed_trackers)  # some trackers worked, some did not
    known = job.status == JobStatus.ALREADY_ON_TRACKER.value      # retrying it means: upload anyway
    discarded = job.status == JobStatus.DISCARDED.value           # same for a game kept out for its kind (beta...)
    if job.status not in {JobStatus.FAILED.value, JobStatus.CANCELLED.value} and not partial and not known and not discarded:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Solo se pueden reintentar los trabajos fallidos, cancelados, descartados o ya presentes en el tracker, o los completados con trackers fallidos"
        )
    stage = "publish" if job.release else "prepare"
    jobs_db.update_job(
        job_id, status=JobStatus.QUEUED.value, stage=stage, error=None, cancel_requested=False, progress=0,
        **({"force_upload": True} if known else {}),
    )
    jobs_db.add_event(
        job_id,
        f"Reintentando los trackers fallidos: {', '.join(failed_trackers)}" if partial
        else "Subiendo aunque ya esté en el tracker" if known else "Subiendo aunque sea una variante descartada" if discarded else f"Reintentando desde la etapa «{stage}»",
        stage=stage,
    )
    _audit("job.retry", request, f"#{job_id}", ", ".join(failed_trackers) if partial else f"desde «{stage}»")
    runner.enqueue(job_id)
    return jobs_db.job_dict(job_id)


class AddTrackers(BaseModel):
    trackers: list[str] = Field(min_length=1, max_length=20)
    review: bool = True            # wait for a review (the description and name of the new tracker can be changed) before uploading


@router.post("/{job_id}/trackers")
def add_trackers(job_id: int, body: AddTrackers, request: Request, user: User = Depends(current_user), runner: JobRunner = Depends(get_runner)) -> dict:
    """Upload a finished job to more trackers. The release is already prepared, so only the new trackers are uploaded to: the ones that
    already worked are kept, exactly as in a retry. With ``review`` the job waits for approval first, as a new job does."""
    job = owned_job(job_id, user)
    if job.status != JobStatus.DONE.value or not job.release:
        raise HTTPException(status.HTTP_409_CONFLICT, "Solo se puede subir a otro tracker un trabajo completado")
    path = Path(str(job.release.get("path") or job.output_path or ""))
    if not path.exists():
        raise HTTPException(status.HTTP_409_CONFLICT, "Los archivos del trabajo ya no están en su carpeta")
    app = load_settings()
    new = list(dict.fromkeys(body.trackers))
    for name in new:
        if name in job.trackers:
            raise HTTPException(status.HTTP_409_CONFLICT, f"{name} ya está en este trabajo" + (" (usa «Reintentar los fallidos»)" if any(
                r["tracker"] == name and not r.get("ok") for r in job.results or []) else ""))
        if app.effective_tracker(name) is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"El tracker {name} no está configurado")
    fields: dict = {"trackers": [*job.trackers, *new], "stage": "publish", "error": None, "cancel_requested": False, "progress": 0, "adding": new,
                    "status": (JobStatus.AWAITING_REVIEW if body.review else JobStatus.QUEUED).value}
    jobs_db.update_job(job_id, **fields)
    jobs_db.add_event(job_id, f"Subir también a: {', '.join(new)}" + (" (esperando revisión)" if body.review else ""), stage="publish")
    audit.record("job.add_trackers", request=request, target=f"#{job_id}", detail=", ".join(new))
    if not body.review:
        runner.enqueue(job_id)
    return jobs_db.job_dict(job_id)


_UPLOAD_LINE = re.compile(r"^(?P<tracker>\S+): OK (?P<url>https?://\S+)")


@router.post("/{job_id}/recover-results")
def recover_results(job_id: int, request: Request, user: User = Depends(current_user)) -> dict:
    """Put back the uploads the job's log says worked but that its record lost (a tracker taken out of the job by mistake): the tracker
    returns to the job and its result is rebuilt from the log line, the latest one when there are several."""
    job = owned_job(job_id, user)
    if not JobStatus(job.status).finished:
        raise HTTPException(status.HTTP_409_CONFLICT, "Espera a que el trabajo termine")
    have = {r["tracker"] for r in job.results or [] if r.get("ok")}
    found: dict[str, str] = {}
    for event in jobs_db.events_after(job_id, 0):
        if (m := _UPLOAD_LINE.match(event.message)) and m["tracker"] not in have:
            found[m["tracker"]] = m["url"]
    if not found:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "El registro del trabajo no tiene subidas que recuperar")
    results = [*(job.results or []), *({"tracker": t, "ok": True, "url": u, "torrent_id": None, "error": None} for t, u in found.items())]
    results = [r for r in results if not (r["tracker"] in found and not r.get("ok"))]  # a failure the log shows as later fixed
    order = {name: i for i, name in enumerate([*found, *job.trackers])}
    trackers = list(dict.fromkeys([*found, *job.trackers]))
    jobs_db.update_job(job_id, trackers=trackers, results=sorted(results, key=lambda r: order.get(r["tracker"], 99)))
    jobs_db.add_event(job_id, f"Subidas recuperadas del registro: {', '.join(found)}", stage="publish")
    audit.record("job.recover_results", request=request, target=f"#{job_id}", detail=", ".join(found))
    return jobs_db.job_dict(job_id)


@router.post("/{job_id}/approve")
def approve_job(
    job_id: int, body: Approval, request: Request, user: User = Depends(current_user), runner: JobRunner = Depends(get_runner)
) -> dict:
    return do_approve(owned_job(job_id, user), body, runner, request)


def do_approve(job: Job, body: Approval, runner: JobRunner, request: Request | None = None) -> dict:
    job_id = job.id
    if job.status != JobStatus.AWAITING_REVIEW.value or not job.release:
        raise HTTPException(status.HTTP_409_CONFLICT, "El trabajo no está esperando revisión")
    fields: dict = {"status": JobStatus.QUEUED.value}
    trackers = list(job.trackers)
    if body.trackers is not None:
        chosen = list(dict.fromkeys(body.trackers))
        unknown = [name for name in chosen if name not in job.trackers]
        if not chosen:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Elige al menos un tracker")
        if unknown:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Trackers que no están en este trabajo: {', '.join(unknown)}")
        # the trackers a finished job already went up to are not part of the choice: dropping them would lose their result
        trackers = [name for name in job.trackers if name in chosen or (job.adding and name not in job.adding)]
        if job.adding and not any(name in job.adding for name in trackers):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Elige al menos un tracker")
        if trackers != job.trackers:
            fields["trackers"] = trackers
            if job.adding:
                fields["adding"] = [name for name in job.adding if name in trackers] or None
            jobs_db.add_event(job_id, f"Solo se sube a: {', '.join(trackers)} (sin {', '.join(t for t in job.trackers if t not in trackers)})", stage="review")
    release = dict(job.release)
    if body.name and body.name != release.get("name"):
        release["name"] = body.name
        jobs_db.add_event(job_id, f"Release renombrado a {body.name}", stage="review")
    if body.description is not None and body.description != release.get("description"):
        release["description"] = body.description
        jobs_db.add_event(job_id, "Descripción editada", stage="review")
    if body.descriptions is not None:
        before = release.get("description_overrides") or {}
        after = merged_overrides(before, body.descriptions, trackers)
        if after != before:
            release["description_overrides"] = after
            changed = sorted(t for t in set(before) | set(after) if before.get(t) != after.get(t))
            jobs_db.add_event(job_id, f"Descripción propia editada: {', '.join(changed)}", stage="review")
    fields["release"] = release
    jobs_db.update_job(job_id, **fields)
    jobs_db.add_event(job_id, "Aprobado", stage="review")
    _audit("job.approve", request, f"#{job_id}", f"{release.get('name', '')} → {', '.join(trackers)}")
    runner.enqueue(job_id)
    return jobs_db.job_dict(job_id)


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job(job_id: int, request: Request, user: User = Depends(current_user)) -> None:
    job = owned_job(job_id, user)
    if not JobStatus(job.status).finished:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cancela el trabajo antes de borrarlo")
    work = get_settings().data_dir / "work" / jobs_db.job_tag(job)  # torrents and screenshots of this job only
    with session_scope() as db:
        db.delete(db.get(Job, job_id))
    shutil.rmtree(work, ignore_errors=True)
    audit.record("job.delete", request=request, target=f"#{job_id}")


def _event_dict(e) -> dict:
    return {"id": e.id, "level": e.level, "stage": e.stage, "message": e.message, "at": e.created_at.isoformat()}


@router.get("/{job_id}/events")
def job_events(job_id: int, after: int = 0, user: User = Depends(current_user)) -> list[dict]:
    owned_job(job_id, user)
    return [_event_dict(e) for e in jobs_db.events_after(job_id, after)]


@router.get("/{job_id}/stream")
async def stream_job(job_id: int, after: int = 0, user: User = Depends(current_user)) -> StreamingResponse:
    """Server-sent events: new log lines plus job state, until the job finishes."""
    owned_job(job_id, user)

    async def gen() -> AsyncIterator[str]:
        cursor = after
        while True:
            for event in await asyncio.to_thread(jobs_db.events_after, job_id, cursor):
                cursor = event.id
                yield f"id: {event.id}\nevent: log\ndata: {json.dumps(_event_dict(event))}\n\n"
            job = await asyncio.to_thread(jobs_db.get_job, job_id)
            if job is None:
                return
            yield f"event: state\ndata: {json.dumps(jobs_db.job_to_dict(job))}\n\n"
            if JobStatus(job.status).finished:
                # one last drain so the final log lines are not lost
                for event in await asyncio.to_thread(jobs_db.events_after, job_id, cursor):
                    yield f"id: {event.id}\nevent: log\ndata: {json.dumps(_event_dict(event))}\n\n"
                yield "event: end\ndata: {}\n\n"
                return
            await asyncio.sleep(1)

    return StreamingResponse(
        gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )
