"""Job persistence helpers shared by the API and the runner."""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.db import session_scope
from app.orm import Job, JobEvent, JobStatus


def job_tag(job: Job) -> str:
    """Folder name for a job's files. Ids are reused after a job is deleted, so the creation time is
    part of the name: a new job never lands in (and mixes with) an old job's leftovers."""
    return f"job-{job.id}-{int(job.created_at.timestamp())}"


def new_job(
    *, created_by: int, source: str, trackers: list[str], anonymous: bool = False,
    dry_run: bool = False, review: bool = True, note: str | None = None, series_mode: str = "auto",
    tmdb_pick: dict | None = None, in_library: bool = False,
) -> int:
    """Insert a queued job and its first log line; the caller has already validated the source and trackers."""
    with session_scope() as db:
        job = Job(
            created_by=created_by, source=source, output_path=source, trackers=trackers,
            anonymous=anonymous, dry_run=dry_run, review=review, series_mode=series_mode, stage="prepare",
            tmdb_pick=tmdb_pick or None, in_library=in_library,
        )
        db.add(job)
        db.flush()
        job_id = job.id
    add_event(job_id, note or "Trabajo creado", stage="queued")
    return job_id


def add_event(job_id: int, message: str, *, level: str = "info", stage: str = "") -> None:
    with session_scope() as db:
        db.add(JobEvent(job_id=job_id, level=level, stage=stage, message=message[:4000]))


def update_job(job_id: int, **fields: Any) -> None:
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None:
            return
        for key, value in fields.items():
            setattr(job, key, value)


_PROGRESS_EVERY = 1.0                       # seconds between two progress writes of one job
_last_progress: dict[int, tuple[int, float]] = {}


def set_progress(job_id: int, pct: int) -> None:
    """The percentage a stage reports. It is only for show, so a busy database must never fail the job: it is written at most once a
    second, only when it changed, and a failed write is skipped (the next one carries the value)."""
    now = time.monotonic()
    last = _last_progress.get(job_id)
    if last and (last[0] == pct or (pct < 100 and now - last[1] < _PROGRESS_EVERY)):
        return
    try:
        update_job(job_id, progress=pct)
    except OperationalError:
        return
    if pct >= 100:
        _last_progress.pop(job_id, None)
    else:
        _last_progress[job_id] = (pct, now)


def get_job(job_id: int) -> Job | None:
    with session_scope() as db:
        return db.get(Job, job_id)


def events_after(job_id: int, after_id: int = 0, limit: int = 500) -> list[JobEvent]:
    with session_scope() as db:
        stmt = (
            select(JobEvent)
            .where(JobEvent.job_id == job_id, JobEvent.id > after_id)
            .order_by(JobEvent.id)
            .limit(limit)
        )
        return list(db.scalars(stmt))


def unfinished_job_ids() -> list[int]:
    """Jobs to resume after a restart. Reviews wait for a human, so they are not requeued."""
    waiting = {s.value for s in JobStatus if s.finished} | {JobStatus.AWAITING_REVIEW.value}
    with session_scope() as db:
        stmt = select(Job.id).where(Job.status.not_in(waiting)).order_by(Job.id)
        return list(db.scalars(stmt))


def job_dict(job_id: int) -> dict[str, Any]:
    """The API view of a job that must exist (the caller already checked it)."""
    job = get_job(job_id)
    if job is None:
        raise LookupError(f"job {job_id} not found")
    return job_to_dict(job)


def job_to_dict(job: Job) -> dict[str, Any]:
    return {
        "id": job.id,
        "source": job.source,
        "status": job.status,
        "stage": job.stage,
        "progress": job.progress,
        "trackers": job.trackers,
        "adding": job.adding,
        "anonymous": job.anonymous,
        "dry_run": job.dry_run,
        "review": job.review,
        "series_mode": job.series_mode,
        "priority": job.priority,
        "tmdb_pick": job.tmdb_pick,
        "in_library": job.in_library,
        "output_path": job.output_path,
        "release": job.release,
        "results": job.results,
        "error": job.error,
        "created_by": job.created_by,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "updated_at": job.updated_at.isoformat() if job.updated_at else None,
    }
