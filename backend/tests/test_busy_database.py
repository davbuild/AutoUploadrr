import pytest
from sqlalchemy.exc import OperationalError

from app import jobs
from app.db import session_scope


def _job() -> int:
    return jobs.new_job(created_by=1, source="/media/x.mkv", trackers=["EMU"])


def _locked(*_args, **_kwargs):
    raise OperationalError("UPDATE jobs SET progress=?", {}, Exception("database is locked"))


def test_the_database_waits_for_a_lock_and_syncs_lightly(client):
    with session_scope() as db:
        timeout = db.connection().exec_driver_sql("PRAGMA busy_timeout").scalar()
        synchronous = db.connection().exec_driver_sql("PRAGMA synchronous").scalar()
        mode = db.connection().exec_driver_sql("PRAGMA journal_mode").scalar()
    assert timeout == 30000 and synchronous == 1 and mode == "wal"          # 1 = NORMAL


def test_progress_is_written_once_per_change_and_not_more_than_once_a_second(client, monkeypatch):
    job_id = _job()
    writes = []
    real = jobs.update_job
    monkeypatch.setattr(jobs, "update_job", lambda jid, **fields: (writes.append(fields["progress"]), real(jid, **fields))[1])
    for pct in (1, 1, 2, 3, 4):
        jobs.set_progress(job_id, pct)
    assert writes == [1]                                                    # the rest came within the same second
    jobs.set_progress(job_id, 100)                                          # the end is always written
    assert writes == [1, 100] and jobs.get_job(job_id).progress == 100
    jobs.set_progress(job_id, 100)
    assert writes == [1, 100, 100]                                          # a finished job forgets its last value, so a retry starts clean


def test_a_busy_database_does_not_fail_the_job(client, monkeypatch):
    job_id = _job()
    monkeypatch.setattr(jobs, "update_job", _locked)
    jobs.set_progress(job_id, 50)                                           # must not raise
    monkeypatch.setattr(jobs, "add_event", _locked)
    with pytest.raises(OperationalError):
        jobs.add_event(job_id, "other errors still surface")
