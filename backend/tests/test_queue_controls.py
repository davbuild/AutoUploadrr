import asyncio
import sqlite3

import pytest

from app import jobs
from app.config import Settings, get_settings
from app.db import init_db
from app.limits import StageLimit
from app.orm import JobStatus
from app.runner import JobRunner

# ---- limits per stage ----------------------------------------------------------------------------------------------

async def _run(limit, getter, n, hold_for=0.05, waits=None):
    peak = 0

    async def job(i):
        nonlocal peak
        async with limit.hold(getter, on_wait=(lambda k: waits.append(k)) if waits is not None else None):
            peak = max(peak, limit.active)
            await asyncio.sleep(hold_for)

    await asyncio.gather(*(job(i) for i in range(n)))
    return peak


async def test_only_the_configured_number_run_at_once():
    waits = []
    assert await _run(StageLimit(), lambda: 2, 6, waits=waits) == 2
    assert waits and set(waits) == {2}                                   # the ones that had to wait were told the limit


async def test_zero_means_no_limit_and_nobody_is_told_to_wait():
    waits = []
    assert await _run(StageLimit(), lambda: 0, 6, waits=waits) == 6 and waits == []


async def test_a_slot_is_released_even_if_the_work_fails():
    limit = StageLimit()
    with pytest.raises(RuntimeError):
        async with limit.hold(lambda: 1):
            raise RuntimeError("boom")
    assert limit.active == 0
    async with limit.hold(lambda: 1):
        assert limit.active == 1


async def test_raising_the_limit_frees_waiting_jobs(monkeypatch):
    monkeypatch.setattr("app.limits.RECHECK", 0.05)
    limit, current = StageLimit(), {"n": 1}
    started = []

    async def job(i):
        async with limit.hold(lambda: current["n"]):
            started.append(i)
            await asyncio.sleep(0.5)

    tasks = [asyncio.create_task(job(i)) for i in range(3)]
    await asyncio.sleep(0.15)
    assert started == [0]
    current["n"] = 3                                                      # the operator raises it in Settings
    await asyncio.sleep(0.2)
    assert sorted(started) == [0, 1, 2]
    await asyncio.gather(*tasks)


# ---- ordering, pause and replacing places in the queue ------------------------------------------------------------

def _job(priority=0):
    job_id = jobs.new_job(created_by=1, source="/media/x.mkv", trackers=["T"])
    jobs.update_job(job_id, priority=priority)
    return job_id


class Recorder:
    """Replaces JobRunner.process so the order in which workers pick jobs can be observed."""

    def __init__(self, runner, delay=0.0):
        self.order, self.running, self.delay = [], 0, delay
        self.peak = 0
        runner.process = self.process

    async def process(self, job_id):
        self.order.append(job_id)
        self.running += 1
        self.peak = max(self.peak, self.running)
        await asyncio.sleep(self.delay)
        self.running -= 1


async def _until(predicate, timeout=3.0):
    end = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError("timed out")
        await asyncio.sleep(0.01)


@pytest.fixture
def runner_env(client):
    """A runner with no workers started yet, on the test database. Tests start workers when they want them."""
    runner = JobRunner(Settings(workers=1))
    yield runner


async def _start_workers(runner, n=1):
    runner._tasks = [asyncio.create_task(runner._worker(i)) for i in range(n)]


async def _stop(runner):
    for t in runner._tasks:
        t.cancel()
    await asyncio.gather(*runner._tasks, return_exceptions=True)


async def test_higher_priority_goes_first_and_equals_keep_their_order(runner_env):
    runner = runner_env
    rec = Recorder(runner)
    normal1, low, high, normal2 = _job(0), _job(-1), _job(1), _job(0)
    runner.set_paused(True)
    for j in (normal1, low, high, normal2):
        runner.enqueue(j)
    await _start_workers(runner)
    runner.set_paused(False)
    await _until(lambda: len(rec.order) == 4)
    assert rec.order == [high, normal1, normal2, low]
    await _stop(runner)


async def test_pausing_stops_new_jobs_but_not_the_running_one(runner_env):
    runner = runner_env
    rec = Recorder(runner, delay=0.2)
    first, second = _job(), _job()
    await _start_workers(runner)
    runner.enqueue(first)
    await _until(lambda: rec.running == 1)
    runner.set_paused(True)
    runner.enqueue(second)
    await _until(lambda: rec.running == 0)                               # the running one was allowed to finish
    await asyncio.sleep(0.2)
    assert rec.order == [first] and runner.paused and runner.queue_state()["waiting"] == 1
    runner.set_paused(False)
    await _until(lambda: rec.order == [first, second])
    await _stop(runner)


async def test_queueing_a_job_again_replaces_its_place_instead_of_running_it_twice(runner_env):
    runner = runner_env
    rec = Recorder(runner)
    other, moved = _job(), _job()
    runner.set_paused(True)
    runner.enqueue(moved)
    runner.enqueue(other)
    jobs.update_job(moved, priority=1)
    runner.enqueue(moved)                                                # the new priority takes the job to the front
    await _start_workers(runner)
    runner.set_paused(False)
    await _until(lambda: len(rec.order) == 2)
    await asyncio.sleep(0.1)
    assert rec.order == [moved, other]


async def test_a_job_a_worker_is_already_processing_is_not_started_again(runner_env):
    runner = runner_env
    rec = Recorder(runner, delay=0.3)
    job_id = _job()
    await _start_workers(runner, 2)
    runner.enqueue(job_id)
    await _until(lambda: rec.running == 1)
    runner.enqueue(job_id)                                               # e.g. a retry clicked while it runs
    await asyncio.sleep(0.4)
    assert rec.order == [job_id] and rec.peak == 1                       # never two at the same time
    assert runner.queue_state()["waiting"] == 0                          # and the skipped entry left nothing behind
    await _stop(runner)


async def test_unfinished_jobs_come_back_in_priority_order_after_a_restart(runner_env):
    runner = runner_env
    rec = Recorder(runner)
    low, high = _job(-1), _job(1)
    runner.set_paused(True)
    for j in jobs.unfinished_job_ids():
        runner.enqueue(j)
    await _start_workers(runner)
    runner.set_paused(False)
    await _until(lambda: len(rec.order) == 2)
    assert rec.order == [high, low]
    await _stop(runner)


# ---- API -----------------------------------------------------------------------------------------------------------

def test_queue_state_and_pausing_from_the_api(client, admin_headers):
    state = client.get("/api/queue", headers=admin_headers).json()
    assert state["paused"] is False and state["limits"] == {"uploads": 0}
    paused = client.post("/api/queue/pause", headers=admin_headers)
    assert paused.status_code == 200 and paused.json()["paused"] is True
    assert client.get("/api/settings", headers=admin_headers).json()["queue_paused"] is True          # remembered
    assert client.post("/api/queue/resume", headers=admin_headers).json()["paused"] is False
    assert client.get("/api/settings", headers=admin_headers).json()["queue_paused"] is False


def test_only_admins_pause_but_everyone_sees_the_state(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    user = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/queue", headers=user).status_code == 200
    assert client.post("/api/queue/pause", headers=user).status_code == 403
    assert client.post("/api/queue/resume", headers=user).status_code == 403
    assert client.get("/api/queue").status_code == 401


def test_a_paused_queue_keeps_new_jobs_waiting(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": "config = {'TRACKERS': {'T': {'announce_url': 'https://t.example/a/pk', 'api_key': 'k'}}}"})
    client.post("/api/queue/pause", headers=admin_headers)
    folder = get_settings().upload_root
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "a.mkv").write_bytes(b"x")
    made = client.post("/api/jobs", headers=admin_headers, json={"source": str(folder / "a.mkv"), "trackers": ["T"], "dry_run": True}).json()
    import time
    time.sleep(0.6)
    assert client.get(f"/api/jobs/{made['id']}", headers=admin_headers).json()["status"] == "queued"
    assert client.get("/api/queue", headers=admin_headers).json()["waiting"] == 1
    client.post("/api/queue/resume", headers=admin_headers)
    for _ in range(40):
        if client.get(f"/api/jobs/{made['id']}", headers=admin_headers).json()["status"] != "queued":
            break
        time.sleep(0.25)
    assert client.get(f"/api/jobs/{made['id']}", headers=admin_headers).json()["status"] != "queued"


def test_priority_from_the_api(client, admin_headers):
    client.post("/api/queue/pause", headers=admin_headers)
    job_id = _job()
    assert jobs.get_job(job_id).priority == 0
    assert client.get(f"/api/jobs/{job_id}", headers=admin_headers).json()["priority"] == 0
    out = client.put(f"/api/jobs/{job_id}/priority", headers=admin_headers, json={"priority": 1})
    assert out.status_code == 200 and out.json()["priority"] == 1
    assert any("Prioridad alta" in e.message for e in jobs.events_after(job_id))
    for bad in (2, -2, "high", None):
        assert client.put(f"/api/jobs/{job_id}/priority", headers=admin_headers, json={"priority": bad}).status_code == 422
    jobs.update_job(job_id, status=JobStatus.DONE.value)
    assert client.put(f"/api/jobs/{job_id}/priority", headers=admin_headers, json={"priority": 0}).status_code == 409
    assert client.put("/api/jobs/9999/priority", headers=admin_headers, json={"priority": 0}).status_code == 404


def test_priority_belongs_to_the_jobs_owner(client, admin_headers):
    job_id = _job()                                                        # created_by=1, the admin
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    assert client.put(f"/api/jobs/{job_id}/priority", headers={"Authorization": f"Bearer {token}"}, json={"priority": 1}).status_code == 404


def test_queue_settings_are_validated_and_kept(client, admin_headers):
    view = client.get("/api/settings", headers=admin_headers).json()
    assert view["max_uploads"] == 0
    body = {"max_uploads": 2}
    saved = client.put("/api/settings/general", headers=admin_headers, json=body).json()
    assert {k: saved[k] for k in body} == body
    assert client.put("/api/settings/general", headers=admin_headers, json={"screenshots": 3}).json()["max_uploads"] == 2
    for bad in ({"max_uploads": -1}, {"max_uploads": 21}):
        assert client.put("/api/settings/general", headers=admin_headers, json=bad).status_code == 422, bad


# ---- databases from before priorities existed ----------------------------------------------------------------------

def test_an_existing_database_gets_the_priority_column(tmp_path, monkeypatch):
    data = tmp_path / "old"
    data.mkdir()
    conn = sqlite3.connect(data / "app.db")
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, password_hash TEXT, role TEXT, created_at TEXT)")
    conn.execute("""CREATE TABLE jobs (id INTEGER PRIMARY KEY, created_by INTEGER, source TEXT, status TEXT,
        stage TEXT, progress INTEGER, trackers TEXT, anonymous INTEGER, dry_run INTEGER, review INTEGER, output_path TEXT,
        release TEXT, results TEXT, error TEXT, cancel_requested INTEGER, created_at TEXT, updated_at TEXT)""")
    conn.execute("INSERT INTO jobs (id, created_by, source, status, stage, progress, trackers, anonymous, dry_run, review, "
                 "cancel_requested) VALUES (7, 1, 'x', 'done', 'publish', 100, '[]', 0, 0, 0, 0)")
    conn.commit()
    conn.close()
    init_db(Settings(data_dir=data))
    init_db(Settings(data_dir=data))                                      # a second start must not try to add it again
    conn = sqlite3.connect(data / "app.db")
    try:
        assert conn.execute("SELECT priority FROM jobs WHERE id = 7").fetchone() == (0,)
    finally:
        conn.close()
