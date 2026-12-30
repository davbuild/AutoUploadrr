from app import jobs
from app.orm import JobStatus


def _job(owner: int = 1, status: JobStatus = JobStatus.QUEUED, **fields) -> int:
    job_id = jobs.new_job(created_by=owner, source="/media/x.mkv", trackers=["T"])
    jobs.update_job(job_id, status=status.value, **fields)
    return job_id


def _batch(client, headers, ids, action, **extra):
    return client.post("/api/jobs/batch", headers=headers, json={"ids": ids, "action": action, **extra})


def _statuses(ids):
    return {i: jobs.get_job(i).status if jobs.get_job(i) else None for i in ids}


def _by_id(out):
    return {r["id"]: r for r in out.json()["results"]}


def _paused(client, headers):
    client.post("/api/queue/pause", headers=headers)         # nothing may run while a test edits jobs


def test_cancel_several_at_once(client, admin_headers):
    _paused(client, admin_headers)
    a, b, c = _job(), _job(), _job(status=JobStatus.AWAITING_REVIEW)
    out = _batch(client, admin_headers, [a, b, c], "cancel")
    assert out.status_code == 200 and out.json()["done"] == 3 and out.json()["failed"] == 0
    assert set(_statuses([a, b, c]).values()) == {"cancelled"}


def test_one_that_cannot_take_the_action_does_not_stop_the_rest(client, admin_headers):
    _paused(client, admin_headers)
    ok, finished = _job(), _job(status=JobStatus.DONE)
    out = _batch(client, admin_headers, [ok, finished, 99999], "cancel")
    results = _by_id(out)
    assert results[ok]["ok"] is True and jobs.get_job(ok).status == "cancelled"
    assert results[finished] == {"id": finished, "ok": False, "message": "El trabajo ya ha terminado"}
    assert results[99999] == {"id": 99999, "ok": False, "message": "No existe ese trabajo"}
    assert (out.json()["done"], out.json()["failed"]) == (1, 2)


def test_retry_follows_the_single_job_rules(client, admin_headers):
    _paused(client, admin_headers)
    failed, cancelled, running = _job(status=JobStatus.FAILED, error="boom"), _job(status=JobStatus.CANCELLED), _job(status=JobStatus.UPLOADING)
    out = _batch(client, admin_headers, [failed, cancelled, running], "retry")
    results = _by_id(out)
    assert results[failed]["ok"] and results[cancelled]["ok"] and not results[running]["ok"]
    assert "Solo se pueden reintentar" in results[running]["message"]
    assert _statuses([failed, cancelled])[failed] == "queued" and jobs.get_job(failed).error is None


def test_delete_only_finished_jobs(client, admin_headers):
    _paused(client, admin_headers)
    done, failed, queued = _job(status=JobStatus.DONE), _job(status=JobStatus.FAILED), _job()
    out = _batch(client, admin_headers, [done, failed, queued], "delete")
    results = _by_id(out)
    assert results[done]["ok"] and results[failed]["ok"] and not results[queued]["ok"]
    assert _statuses([done, failed, queued]) == {done: None, failed: None, queued: "queued"}
    assert "Cancela el trabajo" in results[queued]["message"]


def test_priority_for_many(client, admin_headers):
    _paused(client, admin_headers)
    a, b, done = _job(), _job(), _job(status=JobStatus.DONE)
    out = _batch(client, admin_headers, [a, b, done], "priority", priority=1)
    assert out.json()["done"] == 2 and jobs.get_job(a).priority == 1 and jobs.get_job(b).priority == 1 and jobs.get_job(done).priority == 0
    assert client.post("/api/jobs/batch", headers=admin_headers, json={"ids": [a], "action": "priority"}).status_code == 422


def test_approve_several_awaiting_review(client, admin_headers):
    _paused(client, admin_headers)
    review = {"name": "Some.Release.2020", "description": ""}
    a, b = _job(status=JobStatus.AWAITING_REVIEW, release=review), _job(status=JobStatus.AWAITING_REVIEW, release=review)
    queued = _job()
    results = _by_id(_batch(client, admin_headers, [a, b, queued], "approve"))
    assert results[a]["ok"] and results[b]["ok"] and not results[queued]["ok"]
    assert results[queued]["message"] == "El trabajo no está esperando revisión"
    assert set(_statuses([a, b]).values()) == {"queued"}


def test_repeated_ids_count_once(client, admin_headers):
    _paused(client, admin_headers)
    a = _job()
    out = _batch(client, admin_headers, [a, a, a], "cancel")
    assert len(out.json()["results"]) == 1 and out.json()["done"] == 1


def test_people_can_only_touch_their_own_jobs(client, admin_headers):
    _paused(client, admin_headers)
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    user = {"Authorization": f"Bearer {token}"}
    uid = next(u["id"] for u in client.get("/api/users", headers=admin_headers).json() if u["email"] == "u@example.com")
    mine, admins = _job(owner=uid), _job(owner=1)
    out = _batch(client, user, [mine, admins], "cancel")
    results = _by_id(out)
    assert results[mine]["ok"] and not results[admins]["ok"] and results[admins]["message"] == "No existe ese trabajo"
    assert jobs.get_job(admins).status == "queued"


def test_validation_and_access(client, admin_headers):
    for bad in ({"ids": [], "action": "cancel"}, {"ids": list(range(101)), "action": "cancel"}, {"ids": [1], "action": "explode"}, {"action": "cancel"}):
        assert client.post("/api/jobs/batch", headers=admin_headers, json=bad).status_code == 422, bad
    assert client.post("/api/jobs/batch", json={"ids": [1], "action": "cancel"}).status_code == 401
    token = client.post("/api/tokens", headers=admin_headers, json={"name": "x"}).json()["token"]
    assert client.post("/api/jobs/batch", headers={"Authorization": f"Bearer {token}"}, json={"ids": [1], "action": "cancel"}).status_code == 403


def test_the_batch_and_each_job_are_audited(client, admin_headers):
    _paused(client, admin_headers)
    a, b = _job(), _job()
    _batch(client, admin_headers, [a, b], "cancel")
    rows = client.get("/api/audit", headers=admin_headers, params={"limit": 50}).json()
    assert sum(1 for r in rows if r["action"] == "job.cancel") == 2
    assert next(r for r in rows if r["action"] == "job.batch")["detail"] == "cancel: 2 de 2"
