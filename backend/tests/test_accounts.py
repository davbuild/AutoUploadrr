import time

from app import jobs as jobs_db
from app.config import get_settings
from app.db import session_scope
from app.orm import Job, JobStatus
from app.ratelimit import LoginLimiter
from tests.conftest import ADMIN

NEW = "a-brand-new-password-1"


def _login(client, email, password):
    return client.post("/api/auth/login", json={"email": email, "password": password})


# ---- password change -----------------------------------------------------------------------

def test_change_password_ends_old_sessions_and_gives_a_fresh_token(client, admin_headers):
    resp = client.post("/api/auth/password", headers=admin_headers,
                       json={"current_password": ADMIN["password"], "new_password": NEW})
    assert resp.status_code == 200
    assert client.get("/api/auth/me", headers=admin_headers).status_code == 401  # old token is dead
    fresh = {"Authorization": f"Bearer {resp.json()['token']}"}
    assert client.get("/api/auth/me", headers=fresh).status_code == 200
    assert _login(client, ADMIN["email"], ADMIN["password"]).status_code == 401
    assert _login(client, ADMIN["email"], NEW).status_code == 200


def test_change_password_checks_the_current_one_and_the_new_one(client, admin_headers):
    wrong = client.post("/api/auth/password", headers=admin_headers, json={"current_password": "nope-nope-nope", "new_password": NEW})
    assert wrong.status_code == 403
    same = client.post("/api/auth/password", headers=admin_headers,
                       json={"current_password": ADMIN["password"], "new_password": ADMIN["password"]})
    assert same.status_code == 422
    short = client.post("/api/auth/password", headers=admin_headers, json={"current_password": ADMIN["password"], "new_password": "short"})
    assert short.status_code == 422
    assert client.get("/api/auth/me", headers=admin_headers).status_code == 200  # nothing changed


def test_admin_can_reset_another_users_password(client, admin_headers):
    made = client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "first-password-1"}).json()
    user_token = _login(client, "u@example.com", "first-password-1").json()["token"]
    assert client.put(f"/api/users/{made['id']}/password", headers=admin_headers, json={"new_password": NEW}).status_code == 204
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {user_token}"}).status_code == 401
    assert _login(client, "u@example.com", NEW).status_code == 200
    # a normal user cannot reset anyone's password
    user_headers = {"Authorization": f"Bearer {_login(client, 'u@example.com', NEW).json()['token']}"}
    assert client.put(f"/api/users/{made['id']}/password", headers=user_headers, json={"new_password": "another-long-one-2"}).status_code == 403
    assert client.put("/api/users/999/password", headers=admin_headers, json={"new_password": NEW}).status_code == 404


# ---- login rate limit -------------------------------------------------------------------------------

def test_limiter_blocks_after_repeated_failures_then_recovers():
    now = [0.0]
    limiter = LoginLimiter(max_per_email=3, max_per_address=10, window=100, clock=lambda: now[0])
    for _ in range(3):
        assert limiter.retry_after("1.1.1.1", "a@x.io") == 0
        limiter.failed("1.1.1.1", "a@x.io")
    wait = limiter.retry_after("1.1.1.1", "A@X.io")  # emails are compared case-insensitively
    assert 0 < wait <= 101
    assert limiter.retry_after("1.1.1.1", "other@x.io") == 0   # a different account is not blocked
    assert limiter.retry_after("2.2.2.2", "a@x.io") == 0       # nor the same account from another address
    now[0] = 101
    assert limiter.retry_after("1.1.1.1", "a@x.io") == 0


def test_limiter_caps_one_address_across_many_accounts_and_success_resets():
    limiter = LoginLimiter(max_per_email=5, max_per_address=4, window=100, clock=lambda: 0.0)
    for i in range(4):
        limiter.failed("9.9.9.9", f"user{i}@x.io")
    assert limiter.retry_after("9.9.9.9", "fresh@x.io") > 0

    limiter = LoginLimiter(max_per_email=3, window=100, clock=lambda: 0.0)
    limiter.failed("1.1.1.1", "a@x.io")
    limiter.failed("1.1.1.1", "a@x.io")
    limiter.succeeded("1.1.1.1", "a@x.io")
    limiter.failed("1.1.1.1", "a@x.io")
    assert limiter.retry_after("1.1.1.1", "a@x.io") == 0


def test_login_endpoint_returns_429_with_retry_after(client):
    from app.api import auth

    auth.limiter = LoginLimiter(max_per_email=3, max_per_address=50, window=900)
    for _ in range(3):
        assert _login(client, ADMIN["email"], "wrong-wrong-wrong").status_code == 401
    blocked = _login(client, ADMIN["email"], ADMIN["password"])  # even the right password waits its turn
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) > 0
    auth.limiter = LoginLimiter()


# ---- job folders ------------------------------------------------------------------------------------

def _job(created_by: int, **kw) -> int:
    with session_scope() as db:
        job = Job(created_by=created_by, source="/media/x.mkv", trackers=["FAKE"],
                  status=JobStatus.FAILED.value, **kw)
        db.add(job)
        db.flush()
        return job.id


def test_a_reused_job_id_gets_a_different_folder(client, admin_headers):
    me = client.get("/api/auth/me", headers=admin_headers).json()["id"]
    first = _job(me)
    tag_first = jobs_db.job_tag(jobs_db.get_job(first))
    assert client.delete(f"/api/jobs/{first}", headers=admin_headers).status_code == 204
    time.sleep(1.1)  # SQLite hands the freed id to the next job; the creation second must differ
    second = _job(me)
    assert second == first
    assert jobs_db.job_tag(jobs_db.get_job(second)) != tag_first


def test_deleting_a_job_removes_only_its_own_work_folder(client, admin_headers):
    me = client.get("/api/auth/me", headers=admin_headers).json()["id"]
    keep, drop = _job(me), _job(me)
    work = get_settings().data_dir / "work"
    for job_id in (keep, drop):
        folder = work / jobs_db.job_tag(jobs_db.get_job(job_id)) / "torrents"
        folder.mkdir(parents=True)
        (folder / "x.torrent").write_bytes(b"x")
    dropped = work / jobs_db.job_tag(jobs_db.get_job(drop))
    kept = work / jobs_db.job_tag(jobs_db.get_job(keep))
    assert client.delete(f"/api/jobs/{drop}", headers=admin_headers).status_code == 204
    assert not dropped.exists() and (kept / "torrents" / "x.torrent").exists()
