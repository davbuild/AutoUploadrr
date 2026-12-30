import sqlite3
from datetime import UTC, datetime

import pytest

from app import jobs
from app.backup import list_backups, make_backup, prune
from app.config import Settings, get_settings
from app.db import init_db, session_scope
from app.orm import JobStatus, User
from app.restore import RestoreError, apply_pending, cancel, last_result, marker_path, pending, stage, validate

NOW = datetime(2026, 3, 1, 12, 0, 0, tzinfo=UTC)


def _data():
    return get_settings().data_dir


def _server_stopped():
    """Close the app's database connections, as they are when the server is not running (where the swap really happens)."""
    import app.db as db

    db._engine.dispose()


def _job(status=JobStatus.DONE):
    job_id = jobs.new_job(created_by=1, source="/media/x.mkv", trackers=["T"])
    jobs.update_job(job_id, status=status.value)
    return job_id


def _job_ids(db_file) -> list[int]:
    conn = sqlite3.connect(db_file)
    try:
        return [r[0] for r in conn.execute("SELECT id FROM jobs ORDER BY id")]
    finally:
        conn.close()


# ---- validation ---------------------------------------------------------------------------------------------------

def test_a_real_backup_validates(client):
    made = make_backup(_data(), keep=3, now=NOW)
    validate(_data() / "backups" / made["name"])


def test_garbage_and_foreign_databases_are_refused(client, tmp_path):
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"this is not a database" * 100)
    with pytest.raises(RestoreError, match="no es una base de datos válida|No se puede abrir"):
        validate(junk)
    foreign = tmp_path / "foreign.db"
    conn = sqlite3.connect(foreign)
    conn.execute("CREATE TABLE something (id INTEGER)")
    conn.commit()
    conn.close()
    with pytest.raises(RestoreError, match="faltan tablas"):
        validate(foreign)


def test_a_copy_without_users_is_refused_because_nobody_could_log_in(client):
    made = make_backup(_data(), keep=3, now=NOW)
    path = _data() / "backups" / made["name"]
    conn = sqlite3.connect(path)
    conn.execute("DELETE FROM users")
    conn.commit()
    conn.close()
    with pytest.raises(RestoreError, match="ningún usuario"):
        validate(path)


def test_settings_encrypted_with_another_key_are_refused(client, admin_headers, monkeypatch):
    client.put("/api/settings/general", headers=admin_headers, json={"screenshots": 6})
    made = make_backup(_data(), keep=3, now=NOW)
    monkeypatch.setattr(get_settings(), "secret_key", "a-completely-different-secret-key")
    with pytest.raises(RestoreError, match="otra clave secreta"):
        validate(_data() / "backups" / made["name"])


def test_a_damaged_file_fails_the_integrity_check(client):
    made = make_backup(_data(), keep=3, now=NOW)
    path = _data() / "backups" / made["name"]
    raw = bytearray(path.read_bytes())
    for i in range(4096 * 2, min(len(raw), 4096 * 4)):          # scribble over a couple of pages
        raw[i] = 0xFF
    path.write_bytes(bytes(raw))
    with pytest.raises(RestoreError):
        validate(path)


# ---- staging and applying -----------------------------------------------------------------------------------------

def test_staging_marks_the_copy_and_cancelling_removes_the_mark(client):
    made = make_backup(_data(), keep=3, now=NOW)
    assert pending(_data()) is None
    stage(_data(), made["name"])
    assert pending(_data()) == made["name"]
    assert cancel(_data()) is True and pending(_data()) is None and cancel(_data()) is False


def test_staging_refuses_unknown_names_and_paths(client):
    for bad in ("nope.db", "../app.db", "aur-1.db", "aur-20260301-120000.db/../../app.db", "pre-restore-x.db"):
        with pytest.raises(RestoreError, match="No existe esa copia"):
            stage(_data(), bad)
    assert not marker_path(_data()).exists()


def test_applying_swaps_the_database_and_keeps_the_old_one(client):
    ids_before = [_job(), _job()]
    made = make_backup(_data(), keep=3, now=NOW)                   # a copy holding two jobs
    _job()
    _job()                                                         # the live database now holds four
    live = _data() / "app.db"
    assert len(_job_ids(live)) == 4
    stage(_data(), made["name"])
    _server_stopped()
    apply_pending(_data(), now=datetime(2026, 3, 2, 8, 30, 0, tzinfo=UTC))
    assert _job_ids(live) == ids_before
    safety = _data() / "backups" / "pre-restore-20260302-083000.db"
    assert len(_job_ids(safety)) == 4                              # nothing was lost: the replaced database is kept
    assert not marker_path(_data()).exists() and not (_data() / "app.db-wal").exists()
    assert last_result(_data()) == {"name": made["name"], "ok": True, "message": "Copia restaurada. La base de datos anterior se guardó como pre-restore-*."}


def test_nothing_to_apply_is_fine(client):
    assert apply_pending(_data()) is None and last_result(_data()) is None


def test_a_staged_copy_that_vanished_or_went_bad_leaves_the_database_alone(client):
    made = make_backup(_data(), keep=3, now=NOW)
    _job()
    before = _job_ids(_data() / "app.db")
    stage(_data(), made["name"])
    (_data() / "backups" / made["name"]).unlink()
    assert apply_pending(_data()) is None
    assert _job_ids(_data() / "app.db") == before and not marker_path(_data()).exists()
    result = last_result(_data())
    assert result["ok"] is False and "no se ha tocado" in result["message"]


def test_the_app_starts_on_the_restored_database(tmp_path, monkeypatch):
    # end to end through the same function the server runs at startup
    data = tmp_path / "boot"
    settings = Settings(data_dir=data)
    monkeypatch.setenv("AUR_DATA_DIR", str(data))
    get_settings.cache_clear()
    init_db(settings)
    with session_scope() as db:
        db.add(User(email="first@example.com", password_hash="x", role="admin"))
    made = make_backup(data, keep=3, now=NOW)
    with session_scope() as db:
        db.add(User(email="second@example.com", password_hash="x", role="user"))
    stage(data, made["name"])
    _server_stopped()
    apply_pending(data)
    init_db(settings)
    with session_scope() as db:
        assert [u.email for u in db.query(User).all()] == ["first@example.com"]
    get_settings.cache_clear()


def test_pre_restore_copies_are_listed_but_never_pruned(client):
    for day in range(1, 5):
        make_backup(_data(), keep=2, now=datetime(2026, 3, day, 12, tzinfo=UTC))
    made = make_backup(_data(), keep=2, now=datetime(2026, 3, 5, 12, tzinfo=UTC))
    stage(_data(), made["name"])
    _server_stopped()
    apply_pending(_data(), now=datetime(2026, 3, 6, 9, tzinfo=UTC))
    names = [b["name"] for b in list_backups(_data())]
    assert "pre-restore-20260306-090000.db" in names
    prune(_data(), 1)
    assert "pre-restore-20260306-090000.db" in [b["name"] for b in list_backups(_data())]
    assert sum(1 for b in list_backups(_data()) if b["name"].startswith("aur-")) == 1


# ---- endpoints ----------------------------------------------------------------------------------------------------

def test_the_panel_stages_cancels_and_reports(client, admin_headers):
    name = client.post("/api/settings/backups", headers=admin_headers).json()["name"]
    listing = client.get("/api/settings/backups", headers=admin_headers).json()
    assert listing["pending"] is None and listing["last_restore"] is None
    staged = client.post(f"/api/settings/backups/{name}/restore", headers=admin_headers)
    assert staged.status_code == 200 and staged.json() == {"pending": name}
    assert client.get("/api/settings/backups", headers=admin_headers).json()["pending"] == name
    assert client.delete("/api/settings/restore", headers=admin_headers).status_code == 204
    assert client.get("/api/settings/backups", headers=admin_headers).json()["pending"] is None
    actions = [r["action"] for r in client.get("/api/audit", headers=admin_headers, params={"limit": 20}).json()]
    assert "backup.restore" in actions and "backup.restore_cancel" in actions


def test_the_panel_refuses_bad_copies(client, admin_headers):
    assert client.post("/api/settings/backups/nope.db/restore", headers=admin_headers).status_code == 422
    name = client.post("/api/settings/backups", headers=admin_headers).json()["name"]
    conn = sqlite3.connect(_data() / "backups" / name)
    conn.execute("DELETE FROM users")
    conn.commit()
    conn.close()
    out = client.post(f"/api/settings/backups/{name}/restore", headers=admin_headers)
    assert out.status_code == 422 and "ningún usuario" in out.json()["detail"]
    assert client.get("/api/settings/backups", headers=admin_headers).json()["pending"] is None


def test_restart_waits_for_idle_unless_forced(client, admin_headers, monkeypatch):
    calls = []
    monkeypatch.setattr("app.api.settings.schedule_restart", lambda: calls.append(1))
    client.post("/api/queue/pause", headers=admin_headers)
    _job(JobStatus.QUEUED)
    blocked = client.post("/api/settings/restart", headers=admin_headers, json={})
    assert blocked.status_code == 409 and "1 trabajo(s)" in blocked.json()["detail"] and calls == []
    forced = client.post("/api/settings/restart", headers=admin_headers, json={"force": True})
    assert forced.status_code == 200 and forced.json() == {"restarting": True} and calls == [1]


def test_restart_when_idle_and_the_audit_trail(client, admin_headers, monkeypatch):
    calls = []
    monkeypatch.setattr("app.api.settings.schedule_restart", lambda: calls.append(1))
    assert client.post("/api/settings/restart", headers=admin_headers, json={}).status_code == 200 and calls == [1]
    assert any(r["action"] == "server.restart" for r in client.get("/api/audit", headers=admin_headers).json())


def test_only_admins_restore_or_restart(client, admin_headers):
    name = client.post("/api/settings/backups", headers=admin_headers).json()["name"]
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    user = {"Authorization": f"Bearer {token}"}
    assert client.post(f"/api/settings/backups/{name}/restore", headers=user).status_code == 403
    assert client.delete("/api/settings/restore", headers=user).status_code == 403
    assert client.post("/api/settings/restart", headers=user, json={}).status_code == 403
    assert client.post("/api/settings/restart", json={}).status_code == 401


def test_checking_a_copy_leaves_no_wal_or_shm_files_next_to_it(client):
    made = make_backup(_data(), keep=3, now=NOW)
    validate(_data() / "backups" / made["name"])
    stage(_data(), made["name"])
    leftovers = [p.name for p in (_data() / "backups").iterdir() if p.name.endswith(("-wal", "-shm"))]
    assert leftovers == []
