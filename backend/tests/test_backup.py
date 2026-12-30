import asyncio
import sqlite3
from datetime import UTC, datetime, timedelta

from app.backup import backup_path, is_due, list_backups, make_backup, prune
from app.config import get_settings
from app.orm import JobStatus
from tests.test_cleanup import _job

NOW = datetime(2026, 3, 1, 12, 0, 0, tzinfo=UTC)


def _data():
    return get_settings().data_dir


def test_a_backup_is_a_valid_copy_of_the_live_database(client, admin_headers):
    me = client.get("/api/auth/me", headers=admin_headers).json()["id"]
    job_id = _job(me, JobStatus.DONE, 1)
    made = make_backup(_data(), keep=3, now=NOW)
    assert made["name"] == "aur-20260301-120000.db" and made["size"] > 0
    copy = sqlite3.connect(_data() / "backups" / made["name"])
    try:
        assert copy.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert copy.execute("SELECT id FROM jobs WHERE id = ?", (job_id,)).fetchone() == (job_id,)
        assert copy.execute("SELECT count(*) FROM users").fetchone()[0] == 1
    finally:
        copy.close()


def test_no_partial_files_are_left_and_the_secret_key_is_never_copied(client):
    (_data() / ".secret_key").write_text("do-not-copy-me")
    make_backup(_data(), keep=3, now=NOW)
    names = sorted(p.name for p in (_data() / "backups").iterdir())
    assert names == ["aur-20260301-120000.db"]
    assert b"do-not-copy-me" not in (_data() / "backups" / names[0]).read_bytes()


def test_only_the_newest_copies_are_kept(client):
    for day in range(1, 6):
        make_backup(_data(), keep=3, now=NOW + timedelta(days=day))
    assert [b["name"] for b in list_backups(_data())] == [
        "aur-20260306-120000.db", "aur-20260305-120000.db", "aur-20260304-120000.db"]
    assert prune(_data(), 1) == 2 and len(list_backups(_data())) == 1
    assert prune(_data(), 0) == 0 and len(list_backups(_data())) == 1          # always keeps at least one


def test_due_when_there_is_none_or_the_last_is_over_a_day_old(client):
    assert is_due(_data(), NOW)
    made = make_backup(_data(), keep=3)
    created = datetime.fromisoformat(made["created"])
    assert not is_due(_data(), created + timedelta(hours=23))
    assert is_due(_data(), created + timedelta(hours=24))


def test_other_files_in_the_folder_are_ignored_and_names_are_not_paths(client):
    make_backup(_data(), keep=3, now=NOW)
    (_data() / "backups" / "notes.txt").write_text("mine")
    assert len(list_backups(_data())) == 1
    for bad in ("../app.db", "notes.txt", "aur-1.db", "aur-20260301-120000.db/../x", "..\\app.db"):
        assert backup_path(_data(), bad) is None


# ---- settings and endpoints --------------------------------------------------------------------------------------

def test_the_backup_settings_have_defaults_and_limits(client, admin_headers):
    view = client.get("/api/settings", headers=admin_headers).json()
    assert (view["backup_enabled"], view["backup_keep"]) == (False, 7)
    saved = client.put("/api/settings/general", headers=admin_headers, json={"backup_enabled": True, "backup_keep": 14}).json()
    assert (saved["backup_enabled"], saved["backup_keep"]) == (True, 14)
    for bad in ({"backup_keep": 0}, {"backup_keep": 61}, {"backup_enabled": "sometimes"}):
        assert client.put("/api/settings/general", headers=admin_headers, json=bad).status_code == 422


def test_create_list_download_and_delete_from_the_api(client, admin_headers):
    assert client.get("/api/settings/backups", headers=admin_headers).json() == {"items": [], "pending": None, "last_restore": None}
    created = client.post("/api/settings/backups", headers=admin_headers)
    assert created.status_code == 201
    name = created.json()["name"]
    assert [b["name"] for b in client.get("/api/settings/backups", headers=admin_headers).json()["items"]] == [name]

    download = client.get(f"/api/settings/backups/{name}", headers=admin_headers)
    assert download.status_code == 200 and download.content.startswith(b"SQLite format 3")
    assert name in download.headers["content-disposition"]

    assert client.delete(f"/api/settings/backups/{name}", headers=admin_headers).status_code == 204
    assert client.get(f"/api/settings/backups/{name}", headers=admin_headers).status_code == 404
    assert client.delete(f"/api/settings/backups/{name}", headers=admin_headers).status_code == 404


def test_the_api_serves_nothing_but_backups(client, admin_headers):
    for bad in ("app.db", "%2e%2e%2fapp.db", "notes.txt"):
        assert client.get(f"/api/settings/backups/{bad}", headers=admin_headers).status_code in (404, 422)
        assert client.delete(f"/api/settings/backups/{bad}", headers=admin_headers).status_code in (404, 405, 422)
    assert (_data() / "app.db").exists()


def test_only_admins_reach_backups(client, admin_headers):
    name = client.post("/api/settings/backups", headers=admin_headers).json()["name"]
    assert client.get("/api/settings/backups").status_code == 401
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    user = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/settings/backups", headers=user).status_code == 403
    assert client.post("/api/settings/backups", headers=user).status_code == 403
    assert client.get(f"/api/settings/backups/{name}", headers=user).status_code == 403
    assert client.delete(f"/api/settings/backups/{name}", headers=user).status_code == 403


def test_the_daily_backup_runs_from_the_janitor_when_switched_on(client, admin_headers, monkeypatch):
    from app.runner import JobRunner

    client.put("/api/settings/general", headers=admin_headers, json={"backup_enabled": True, "backup_keep": 2})
    runner = client.app.state.runner if hasattr(client.app.state, "runner") else None
    assert runner is not None
    calls = []

    async def stop_after_one_round(seconds):
        calls.append(seconds)
        raise asyncio.CancelledError

    monkeypatch.setattr("app.runner.asyncio.sleep", stop_after_one_round)
    try:
        asyncio.run(JobRunner._janitor(runner))
    except asyncio.CancelledError:
        pass
    assert calls == [3600] and len(list_backups(_data())) == 1
