import logging

from app import jobs
from app.orm import JobStatus

USER = {"email": "u@example.com", "password": "a-long-password-1"}


def _job(owner, status, **fields):
    job_id = jobs.new_job(created_by=owner, source="/media/x.mkv", trackers=["T"])
    jobs.update_job(job_id, status=status.value, **fields)
    return job_id


def _user(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json=USER)
    token = client.post("/api/auth/login", json=USER).json()["token"]
    uid = next(u["id"] for u in client.get("/api/users", headers=admin_headers).json() if u["email"] == USER["email"])
    return uid, {"Authorization": f"Bearer {token}"}


def test_requires_a_session(client):
    assert client.get("/api/system/health").status_code == 401


def test_reports_disk_queue_and_counts(client, admin_headers):
    client.post("/api/queue/pause", headers=admin_headers)
    _job(1, JobStatus.DONE)
    _job(1, JobStatus.FAILED, error="boom")
    body = client.get("/api/system/health", headers=admin_headers).json()
    assert set(body["disk"]) == {"free", "total", "min_free"}
    assert body["queue"]["paused"] is True and body["queue"]["waiting"] == 0
    assert body["jobs"]["done"] == 1 and body["jobs"]["failed"] == 1 and body["jobs"]["queued"] == 0


def test_latest_failed_jobs_are_scoped_and_trimmed(client, admin_headers):
    client.post("/api/queue/pause", headers=admin_headers)
    uid, user_headers = _user(client, admin_headers)
    mine = _job(uid, JobStatus.FAILED, error="  mine   failed\n42 ")
    theirs = _job(1, JobStatus.FAILED, error="x" * 400)
    _job(1, JobStatus.FAILED)                                    # no message: nothing to show
    _job(1, JobStatus.DONE, error="old")                         # not failed
    as_user = client.get("/api/system/health", headers=user_headers).json()
    assert [f["job_id"] for f in as_user["failed_jobs"]] == [mine]
    assert as_user["failed_jobs"][0]["message"] == "mine failed 42"
    everyone = client.get("/api/system/health", headers=admin_headers).json()["failed_jobs"]
    assert {f["job_id"] for f in everyone} == {theirs, mine}
    long = next(f for f in everyone if f["job_id"] == theirs)
    assert len(long["message"]) == 300 and long["message"].endswith("…")


def test_log_errors_only_for_admins(client, admin_headers):
    _, user_headers = _user(client, admin_headers)
    logging.getLogger("app.test").error("something broke")
    assert any(r["message"] == "something broke" for r in client.get("/api/system/health", headers=admin_headers).json()["log_errors"])
    assert client.get("/api/system/health", headers=user_headers).json()["log_errors"] == []
