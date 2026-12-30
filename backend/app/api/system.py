from __future__ import annotations

from collections import Counter

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select

from app import observability, version
from app.api.deps import admin_user, current_user
from app.api.settings import stats as job_and_disk_stats
from app.config import get_settings
from app.db import session_scope
from app.diskspace import disk_usage
from app.orm import Job, JobStatus, Role, User, UserSession

router = APIRouter(prefix="/api", tags=["system"])

RECENT_ERRORS = 10


def _short(text: str, limit: int = 300) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


@router.get("/system/health")
def health_overview(request: Request, user: User = Depends(current_user)) -> dict:
    """One look at how the service is doing: the disk uploads fill, the queue and the latest errors.

    Disk and per-status counts come from `/api/stats` and the queue from the runner; the errors are the latest failed jobs (your own unless
    you are an admin) and, for an admin only, the latest error lines of the server log.
    """
    base = job_and_disk_stats(user)
    with session_scope() as db:
        query = select(Job).where(Job.status == JobStatus.FAILED.value, Job.error.is_not(None)).order_by(Job.updated_at.desc(), Job.id.desc()).limit(RECENT_ERRORS)
        if user.role != Role.ADMIN.value:
            query = query.where(Job.created_by == user.id)
        failed = [{"job_id": j.id, "at": j.updated_at.isoformat(), "message": _short(j.error or "")} for j in db.scalars(query)]
    log = observability.BUFFER.search(level="error", limit=RECENT_ERRORS) if user.role == Role.ADMIN.value else []
    return {
        "disk": base["disk"], "jobs": base["jobs"], "queue": request.app.state.runner.queue_state(),
        "failed_jobs": failed, "log_errors": [{"at": r["at"], "logger": r["logger"], "message": r["message"]} for r in log],
    }


@router.get("/version")
def get_version(_: User = Depends(current_user)) -> dict:
    """Which build is running. Behind the login on purpose: it tells an outsider which release to look for flaws in."""
    return version.info()


@router.get("/metrics", response_class=PlainTextResponse)
def metrics(request: Request, _: User = Depends(admin_user)) -> str:
    """Prometheus text format. Admin only (use an administrator's API token as the bearer credential in the scrape config)."""
    settings = get_settings()
    with session_scope() as db:
        job_counts = {s.value: 0 for s in JobStatus} | {st: n for st, n in db.execute(select(Job.status, func.count()).group_by(Job.status)).all()}
        results: Counter[tuple[str, str]] = Counter()
        for (outcomes,) in db.execute(select(Job.results).where(Job.dry_run.is_(False), Job.status.in_(["done", "failed"]))):
            for r in outcomes or []:
                results[(str(r.get("tracker") or "?"), "ok" if r.get("ok") else "failed")] += 1
        open_sessions = db.scalar(select(func.count()).select_from(UserSession)) or 0
    usage = disk_usage(settings.upload_root)
    return observability.render(
        info=version.info(), jobs=job_counts, results=[(t, r, n) for (t, r), n in sorted(results.items())],
        queue=request.app.state.runner.queue_state(), disk=(usage.free, usage.total), requests=request.app.state.request_stats, sessions=open_sessions,
    )


@router.get("/logs")
def server_log(level: str | None = Query(default=None, pattern="^(?i)(info|warning|error)$"), q: str | None = Query(default=None, max_length=100),
               limit: int = Query(default=200, ge=1, le=2000), _: User = Depends(admin_user)) -> list[dict]:
    """The latest server log lines, newest first, with keys, tokens and passkeys already hidden."""
    return observability.BUFFER.search(level=level, q=q, limit=limit)


@router.get("/logs/download", response_class=PlainTextResponse)
def download_log(_: User = Depends(admin_user)) -> PlainTextResponse:
    lines = [f"{r['at']} {r['level']:<7} {r['logger']}: {r['message']}" for r in reversed(observability.BUFFER.search(limit=2000))]
    return PlainTextResponse("\n".join(lines) + "\n", headers={"Content-Disposition": 'attachment; filename="autouploadrr.log"'})
