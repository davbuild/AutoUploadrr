import sqlite3
from datetime import UTC, datetime

import pytest

from app import backupcrypto, jobs
from app.backup import list_backups, make_backup, prune
from app.backupcrypto import NotEncrypted, WrongPassphrase, decrypt_file, encrypt_file
from app.config import get_settings
from app.restore import STAGED, RestoreError, apply_pending, stage, validate

PASS = "correct horse battery staple"
NOW = datetime(2026, 3, 1, 12, 0, 0, tzinfo=UTC)
CSRF = {"X-AUR-CSRF": "1"}


def _data():
    return get_settings().data_dir


def _server_stopped():
    import app.db as db

    db._engine.dispose()


def _job():
    return jobs.new_job(created_by=1, source="/media/x.mkv", trackers=["T"])


# ---- the file format ----------------------------------------------------------------------------------------------

def test_a_file_round_trips_and_the_sealed_one_reveals_nothing(tmp_path):
    plain = tmp_path / "a.db"
    plain.write_bytes(b"SQLite format 3\x00" + b"secret contents " * 500)
    sealed, back = tmp_path / "a.db.enc", tmp_path / "back.db"
    encrypt_file(plain, sealed, PASS)
    assert sealed.read_bytes().startswith(backupcrypto.MAGIC) and b"secret contents" not in sealed.read_bytes() and b"SQLite" not in sealed.read_bytes()
    decrypt_file(sealed, back, PASS)
    assert back.read_bytes() == plain.read_bytes() and not list(tmp_path.glob("*.part"))


def test_the_same_data_and_passphrase_never_give_the_same_file(tmp_path):
    plain = tmp_path / "a.db"
    plain.write_bytes(b"x" * 1000)
    encrypt_file(plain, tmp_path / "1.enc", PASS)
    encrypt_file(plain, tmp_path / "2.enc", PASS)
    assert (tmp_path / "1.enc").read_bytes() != (tmp_path / "2.enc").read_bytes()


def test_a_wrong_passphrase_or_a_damaged_file_is_detected(tmp_path):
    plain = tmp_path / "a.db"
    plain.write_bytes(b"x" * 1000)
    sealed = tmp_path / "a.enc"
    encrypt_file(plain, sealed, PASS)
    with pytest.raises(WrongPassphrase):
        decrypt_file(sealed, tmp_path / "out", "not the passphrase")
    raw = bytearray(sealed.read_bytes())
    raw[-10] ^= 0xFF
    sealed.write_bytes(bytes(raw))
    with pytest.raises(WrongPassphrase):
        decrypt_file(sealed, tmp_path / "out", PASS)
    assert not (tmp_path / "out").exists()


def test_a_file_that_is_not_ours_is_not_decrypted(tmp_path):
    other = tmp_path / "x.enc"
    other.write_bytes(b"just some bytes")
    with pytest.raises(NotEncrypted):
        decrypt_file(other, tmp_path / "out", PASS)
    short = tmp_path / "s.enc"
    short.write_bytes(backupcrypto.MAGIC)
    with pytest.raises(NotEncrypted):
        decrypt_file(short, tmp_path / "out", PASS)


# ---- making them -------------------------------------------------------------------------------------------------------

def test_an_encrypted_backup_is_the_only_file_left_and_is_listed_as_such(client):
    made = make_backup(_data(), keep=3, now=NOW, passphrase=PASS)
    assert made["name"] == "aur-20260301-120000.db.enc" and made["encrypted"] is True
    assert [p.name for p in (_data() / "backups").iterdir()] == ["aur-20260301-120000.db.enc"]
    assert b"SQLite format" not in (_data() / "backups" / made["name"]).read_bytes()


def test_plain_and_sealed_copies_are_pruned_together_by_age(client):
    make_backup(_data(), keep=2, now=datetime(2026, 3, 1, 12, tzinfo=UTC))
    make_backup(_data(), keep=2, now=datetime(2026, 3, 2, 12, tzinfo=UTC), passphrase=PASS)
    make_backup(_data(), keep=2, now=datetime(2026, 3, 3, 12, tzinfo=UTC), passphrase=PASS)
    assert [b["name"] for b in list_backups(_data())] == ["aur-20260303-120000.db.enc", "aur-20260302-120000.db.enc"]
    assert prune(_data(), 1) == 1


# ---- restoring them ----------------------------------------------------------------------------------------------------

def test_a_sealed_copy_needs_its_passphrase_to_be_staged(client):
    made = make_backup(_data(), keep=3, now=NOW, passphrase=PASS)
    with pytest.raises(RestoreError, match="está cifrada"):
        stage(_data(), made["name"])
    with pytest.raises(RestoreError, match="incorrecta"):
        stage(_data(), made["name"], "not the passphrase")
    assert not (_data() / STAGED).exists() and not (_data() / "restore.pending").exists()


def test_restoring_a_sealed_copy_swaps_the_database_and_leaves_no_plain_file(client):
    _job()
    _job()
    made = make_backup(_data(), keep=3, now=NOW, passphrase=PASS)
    _job()
    stage(_data(), made["name"], PASS)
    assert (_data() / STAGED).is_file()                         # opened now, because the passphrase is needed now
    _server_stopped()
    assert apply_pending(_data(), now=datetime(2026, 3, 2, tzinfo=UTC)) == made["name"]
    conn = sqlite3.connect(_data() / "app.db")
    try:
        assert conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == 2
    finally:
        conn.close()
    assert not (_data() / STAGED).exists()


def test_cancelling_removes_the_opened_copy(client):
    from app.restore import cancel

    made = make_backup(_data(), keep=3, now=NOW, passphrase=PASS)
    stage(_data(), made["name"], PASS)
    assert cancel(_data()) is True and not (_data() / STAGED).exists()


def test_a_sealed_copy_of_something_that_is_not_our_database_is_refused_and_cleaned_up(client, tmp_path):
    bogus = tmp_path / "bogus.db"
    bogus.write_bytes(b"not a database at all" * 100)
    sealed = _data() / "backups" / "aur-20260301-120000.db.enc"
    sealed.parent.mkdir(parents=True, exist_ok=True)
    encrypt_file(bogus, sealed, PASS)
    with pytest.raises(RestoreError):
        stage(_data(), sealed.name, PASS)
    assert not (_data() / STAGED).exists()
    with pytest.raises(RestoreError):
        validate(bogus)


# ---- settings and API ---------------------------------------------------------------------------------------------------

def test_encryption_needs_a_passphrase_and_the_passphrase_is_never_returned(client, admin_headers):
    view = client.get("/api/settings", headers=admin_headers).json()
    assert (view["backup_encrypt"], view["backup_passphrase_set"]) == (False, False)
    assert client.put("/api/settings/general", headers=admin_headers, json={"backup_encrypt": True}).status_code == 422
    assert client.put("/api/settings/general", headers=admin_headers, json={"backup_passphrase": "short"}).status_code == 422
    saved = client.put("/api/settings/general", headers=admin_headers, json={"backup_encrypt": True, "backup_passphrase": PASS})
    assert saved.status_code == 200 and saved.json()["backup_passphrase_set"] is True and PASS not in saved.text
    assert PASS not in client.get("/api/settings", headers=admin_headers).text
    kept = client.put("/api/settings/general", headers=admin_headers, json={"screenshots": 3}).json()
    assert kept["backup_encrypt"] is True and kept["backup_passphrase_set"] is True
    cleared = client.put("/api/settings/general", headers=admin_headers, json={"backup_encrypt": False, "backup_passphrase": ""}).json()
    assert cleared["backup_passphrase_set"] is False


def test_removing_the_passphrase_while_encryption_is_on_is_refused(client, admin_headers):
    client.put("/api/settings/general", headers=admin_headers, json={"backup_encrypt": True, "backup_passphrase": PASS})
    assert client.put("/api/settings/general", headers=admin_headers, json={"backup_passphrase": ""}).status_code == 422


def test_the_panel_makes_sealed_copies_and_restores_them_with_the_saved_passphrase(client, admin_headers):
    client.put("/api/settings/general", headers=admin_headers, json={"backup_encrypt": True, "backup_passphrase": PASS})
    made = client.post("/api/settings/backups", headers=admin_headers)
    assert made.status_code == 201 and made.json()["name"].endswith(".db.enc") and made.json()["encrypted"] is True
    name = made.json()["name"]
    listing = client.get("/api/settings/backups", headers=admin_headers).json()["items"]
    assert listing[0]["encrypted"] is True
    assert client.post(f"/api/settings/backups/{name}/restore", headers=admin_headers).json() == {"pending": name}      # saved passphrase
    client.delete("/api/settings/restore", headers=admin_headers)
    other = client.post(f"/api/settings/backups/{name}/restore", headers=admin_headers, json={"passphrase": "something else entirely"})
    assert other.status_code == 422 and "incorrecta" in other.json()["detail"]
    explicit = client.post(f"/api/settings/backups/{name}/restore", headers=admin_headers, json={"passphrase": PASS})
    assert explicit.status_code == 200


def test_downloading_a_sealed_copy_gives_the_sealed_bytes(client, admin_headers):
    client.put("/api/settings/general", headers=admin_headers, json={"backup_encrypt": True, "backup_passphrase": PASS})
    name = client.post("/api/settings/backups", headers=admin_headers).json()["name"]
    body = client.get(f"/api/settings/backups/{name}", headers=admin_headers).content
    assert body.startswith(backupcrypto.MAGIC) and b"SQLite format" not in body


def test_the_daily_backup_uses_the_passphrase_when_switched_on(client, admin_headers, monkeypatch):
    import asyncio

    from app.runner import JobRunner

    client.put("/api/settings/general", headers=admin_headers, json={"backup_enabled": True, "backup_keep": 2, "backup_encrypt": True, "backup_passphrase": PASS})
    runner = client.app.state.runner

    async def stop_after_one_round(seconds):
        raise asyncio.CancelledError

    monkeypatch.setattr("app.runner.asyncio.sleep", stop_after_one_round)
    try:
        asyncio.run(JobRunner._janitor(runner))
    except asyncio.CancelledError:
        pass
    assert [b["encrypted"] for b in list_backups(_data())] == [True]
