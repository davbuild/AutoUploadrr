import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app import jobs as jobs_db
from app.cleanup import purge_old_jobs
from app.config import get_settings
from app.db import session_scope
from app.orm import Job, JobEvent, JobStatus, utcnow
from app.runner import JobRunner


def _job(created_by: int, status: JobStatus, days_old: float, *, output: str | None = None) -> int:
    stamp = utcnow() - timedelta(days=days_old)
    with session_scope() as db:
        job = Job(created_by=created_by, source="/media/x.mkv", trackers=["T"], status=status.value,
                  output_path=output, created_at=stamp, updated_at=stamp)
        db.add(job)
        db.flush()
        db.add(JobEvent(job_id=job.id, message="a log line"))
        return job.id


def _work(job_id: int):
    folder = get_settings().data_dir / "work" / jobs_db.job_tag(jobs_db.get_job(job_id))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "x.torrent").write_bytes(b"x")
    return folder


def _exists(job_id: int) -> bool:
    return jobs_db.get_job(job_id) is not None


def _events(job_id: int) -> int:
    with session_scope() as db:
        return db.scalar(select(func.count()).select_from(JobEvent).where(JobEvent.job_id == job_id))


def test_only_old_finished_jobs_are_removed(client, admin_headers):
    me = client.get("/api/auth/me", headers=admin_headers).json()["id"]
    old = {s: _job(me, s, 40) for s in (JobStatus.DONE, JobStatus.FAILED, JobStatus.CANCELLED)}
    recent_done = _job(me, JobStatus.DONE, 5)
    # anything not finished is kept however old it is: it still needs a person or a worker
    keep = {s: _job(me, s, 400) for s in (JobStatus.QUEUED, JobStatus.PROCESSING, JobStatus.PROCESSING,
                                          JobStatus.AWAITING_REVIEW, JobStatus.UPLOADING)}

    assert purge_old_jobs(30, data_dir=get_settings().data_dir) == 3
    assert not any(_exists(j) for j in old.values())
    assert _exists(recent_done) and all(_exists(j) for j in keep.values())


def test_log_lines_and_scratch_folders_go_with_the_job_but_media_stays(client, admin_headers, tmp_path):
    me = client.get("/api/auth/me", headers=admin_headers).json()["id"]
    media = tmp_path / "media" / "downloads" / "job-x" / "Movie.mkv"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"video")
    doomed = _job(me, JobStatus.DONE, 60, output=str(media.parent))
    survivor = _job(me, JobStatus.DONE, 1)
    doomed_work, survivor_work = _work(doomed), _work(survivor)
    assert _events(doomed) == 1

    assert purge_old_jobs(30, data_dir=get_settings().data_dir) == 1
    assert _events(doomed) == 0                                  # cascade
    assert not doomed_work.exists() and (survivor_work / "x.torrent").exists()
    assert media.exists(), "the user's media must never be deleted: it may be seeding"


def test_zero_or_negative_days_do_nothing(client, admin_headers):
    me = client.get("/api/auth/me", headers=admin_headers).json()["id"]
    ancient = _job(me, JobStatus.DONE, 5000)
    assert purge_old_jobs(0, data_dir=get_settings().data_dir) == 0
    assert purge_old_jobs(-3, data_dir=get_settings().data_dir) == 0
    assert _exists(ancient)


def test_the_cutoff_is_by_last_activity(client, admin_headers):
    me = client.get("/api/auth/me", headers=admin_headers).json()["id"]
    edge = _job(me, JobStatus.DONE, 30.5)
    fresh = _job(me, JobStatus.DONE, 29.5)
    purge_old_jobs(30, data_dir=get_settings().data_dir)
    assert not _exists(edge) and _exists(fresh)


# ---- settings and the "clean now" button ------------------------------------------------------------

def test_retention_setting_roundtrip_and_validation(client, admin_headers):
    assert client.get("/api/settings", headers=admin_headers).json()["job_retention_days"] == 0   # off by default
    saved = client.put("/api/settings/general", headers=admin_headers, json={"job_retention_days": 90}).json()
    assert saved["job_retention_days"] == 90
    assert client.put("/api/settings/general", headers=admin_headers, json={"screenshots": 2}).json()["job_retention_days"] == 90
    for bad in (-1, 5000):
        assert client.put("/api/settings/general", headers=admin_headers, json={"job_retention_days": bad}).status_code == 422


def test_clean_now_uses_the_typed_days_or_the_saved_ones_and_needs_admin(client, admin_headers):
    me = client.get("/api/auth/me", headers=admin_headers).json()["id"]
    old, recent = _job(me, JobStatus.FAILED, 50), _job(me, JobStatus.FAILED, 2)

    assert client.post("/api/settings/cleanup", headers=admin_headers, json={}).status_code == 409      # nothing chosen yet
    assert client.post("/api/settings/cleanup", headers=admin_headers, json={"days": 0}).status_code == 422
    done = client.post("/api/settings/cleanup", headers=admin_headers, json={"days": 30})
    assert done.status_code == 200 and done.json() == {"deleted": 1, "days": 30}
    assert not _exists(old) and _exists(recent)

    client.put("/api/settings/general", headers=admin_headers, json={"job_retention_days": 1})
    assert client.post("/api/settings/cleanup", headers=admin_headers, json={}).json() == {"deleted": 1, "days": 1}

    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    assert client.post("/api/settings/cleanup", headers={"Authorization": f"Bearer {token}"}, json={"days": 1}).status_code == 403


# ---- the hourly janitor -------------------------------------------------------------------------------

async def test_the_janitor_purges_when_enabled_and_survives_errors(client, admin_headers, monkeypatch):
    me = client.get("/api/auth/me", headers=admin_headers).json()["id"]
    old = _job(me, JobStatus.DONE, 100)
    client.put("/api/settings/general", headers=admin_headers, json={"job_retention_days": 30})

    async def stop_after_first_pass(_seconds):
        raise asyncio.CancelledError

    monkeypatch.setattr("app.runner.asyncio.sleep", stop_after_first_pass)
    with pytest.raises(asyncio.CancelledError):
        await JobRunner(get_settings())._janitor()
    assert not _exists(old)

    calls = []

    def exploding(*a, **k):
        calls.append(1)
        raise RuntimeError("disk on fire")

    monkeypatch.setattr("app.runner.purge_old_jobs", exploding)
    with pytest.raises(asyncio.CancelledError):
        await JobRunner(get_settings())._janitor()   # the error is logged, not raised; the loop reaches its sleep
    assert calls == [1]
