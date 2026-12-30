"""Housekeeping: remove the history of old, finished jobs.

Only database rows (the job and its log) and the job's scratch folder (screenshots, .torrent copies) go.
The media is never touched: qBittorrent may still be seeding it and it is the user's file.
"""

from __future__ import annotations

import shutil
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from app.db import session_scope
from app.jobs import job_tag
from app.orm import Job, JobStatus, utcnow

FINISHED = [s.value for s in JobStatus if s.finished]  # done, failed, cancelled — never queued, running or in review


def purge_old_jobs(days: int, *, data_dir: Path, now: datetime | None = None) -> int:
    """Delete finished jobs last touched more than ``days`` days ago. Returns how many were removed."""
    if days <= 0:
        return 0
    cutoff = (now or utcnow()) - timedelta(days=days)
    with session_scope() as db:
        old = list(db.scalars(select(Job).where(Job.status.in_(FINISHED), Job.updated_at < cutoff)))
        tags = [job_tag(job) for job in old]
        for job in old:
            db.delete(job)  # the log lines go with it (ON DELETE CASCADE)
    for tag in tags:
        shutil.rmtree(data_dir / "work" / tag, ignore_errors=True)
    return len(tags)
