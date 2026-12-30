import os
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import keyrotation, totp
from app.config import get_settings
from app.db import session_scope
from app.keyrotation import KEY_FILE, PENDING, RotationError, recover_pending, rotate
from app.orm import KV, User
from app.security import decrypt_json
from tests.conftest import ADMIN

TMDB = "a" * 32
SECRET_VALUE = "tracker-secret-key-123"
CSRF = {"X-AUR-CSRF": "1"}


def _data():
    return get_settings().data_dir


def _key_file():
    return _data() / KEY_FILE


def _configure(client, headers):
    client.post("/api/settings/import", headers=headers, json={"content": f"config = {{'TRACKERS': {{'T': {{'announce_url': 'https://t.example/a/pk', 'api_key': '{SECRET_VALUE}'}}}}}}"})
    client.put("/api/settings/general", headers=headers, json={"tmdb_api_key": TMDB})


def _enrol_2fa(client, headers) -> str:
    secret = client.post("/api/auth/2fa/setup", headers=headers).json()["secret"]
    assert client.post("/api/auth/2fa/enable", headers=headers, json={"code": totp._code(secret, totp.current_step())}).status_code == 200
    return secret


def _raw_kv() -> str:
    conn = sqlite3.connect(_data() / "app.db")
    try:
        return conn.execute("SELECT value FROM kv WHERE key = 'app'").fetchone()[0]
    finally:
        conn.close()


def _login(client, code=None):
    return client.post("/api/auth/login", json={**ADMIN, **({"code": code} if code else {})})


# ---- rotating ------------------------------------------------------------------------------------------------------

def test_rotation_moves_settings_and_two_factor_to_the_new_key_and_everything_still_works(client, admin_headers):
    _configure(client, admin_headers)
    secret = _enrol_2fa(client, admin_headers)
    old_key = _key_file().read_text().strip()
    before = _raw_kv()

    out = client.post("/api/settings/rotate-key", headers=admin_headers, json={"password": ADMIN["password"]})
    assert out.status_code == 200, out.text
    assert out.json()["rotated"] == {"settings": 1, "two_factor": 1}
    new_key = _key_file().read_text().strip()
    assert new_key != old_key and len(new_key) >= 48 and not (_data() / PENDING).exists()
    assert _raw_kv() != before                                              # the stored ciphertext really changed
    assert old_key not in out.text and new_key not in out.text

    # the app reads its settings and the 2FA secret with the new key
    stored = decrypt_json(_raw_kv())
    assert stored["tmdb_api_key"] == TMDB and stored["trackers"][0]["api_key"] == SECRET_VALUE
    with session_scope() as db:
        assert decrypt_json(db.get(User, 1).totp_secret) == secret
    again = _login(client)
    assert again.status_code == 200 and again.json() == {"two_factor_required": True}
    step = totp.current_step() + 1
    assert _login(client, totp._code(secret, step)).status_code == 200
    assert client.get("/api/settings", headers={"Authorization": "Bearer " + out.json()["token"]}).json()["tmdb_configured"] is True


def test_the_old_key_no_longer_opens_anything(client, admin_headers):
    _configure(client, admin_headers)
    old_key = _key_file().read_text().strip()
    client.post("/api/settings/rotate-key", headers=admin_headers, json={"password": ADMIN["password"]})
    with pytest.raises(Exception):  # noqa: B017 - InvalidToken
        keyrotation.fernet_for(old_key).decrypt(_raw_kv().encode())
    keyrotation.fernet_for(_key_file().read_text().strip()).decrypt(_raw_kv().encode())


def test_everyone_is_signed_out_except_the_person_who_rotated(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    other = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]}
    out = client.post("/api/settings/rotate-key", headers=admin_headers, json={"password": ADMIN["password"]})
    assert client.get("/api/auth/me", headers=other).status_code == 401
    assert client.get("/api/auth/me", headers=admin_headers).status_code == 401                   # the token they had was signed with the old key
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer " + out.json()["token"]}).status_code == 200


def test_the_browser_that_rotated_stays_signed_in(browser):
    browser.post("/api/auth/login", json=ADMIN)
    out = browser.post("/api/settings/rotate-key", headers=CSRF, json={"password": ADMIN["password"]})
    assert out.status_code == 200 and "aur_session=" in out.headers["set-cookie"]
    assert browser.get("/api/auth/me").status_code == 200


def test_it_needs_the_password_and_an_admin(client, admin_headers):
    old_key = _key_file().read_text().strip()
    assert client.post("/api/settings/rotate-key", headers=admin_headers, json={"password": "wrong-password-123"}).status_code == 403
    assert _key_file().read_text().strip() == old_key
    assert client.post("/api/settings/rotate-key", json={"password": ADMIN["password"]}).status_code == 401
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    user = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]}
    assert client.post("/api/settings/rotate-key", headers=user, json={"password": "a-long-password-1"}).status_code == 403


def test_a_key_given_in_the_environment_cannot_be_rotated_from_the_panel(client, admin_headers, monkeypatch):
    monkeypatch.setattr(get_settings(), "secret_key", "an-environment-supplied-secret-key-123456")
    out = client.post("/api/settings/rotate-key", headers={}, json={"password": ADMIN["password"]})
    assert out.status_code == 401                                                                  # (its own tokens are signed with another key)
    with pytest.raises(RotationError, match="AUR_SECRET_KEY"):
        rotate(get_settings())


def test_data_that_does_not_open_with_the_current_key_stops_the_rotation_and_changes_nothing(client, admin_headers):
    _configure(client, admin_headers)
    with session_scope() as db:
        db.add(KV(key="stale", value=keyrotation.fernet_for("some-other-key-entirely").encrypt(b"{}").decode()))
    old_key, before = _key_file().read_text().strip(), _raw_kv()
    out = client.post("/api/settings/rotate-key", headers=admin_headers, json={"password": ADMIN["password"]})
    assert out.status_code == 409 and "no se ha cambiado nada" in out.json()["detail"]
    assert _key_file().read_text().strip() == old_key and _raw_kv() == before and not (_data() / PENDING).exists()
    assert client.get("/api/settings", headers=admin_headers).status_code == 200


def test_a_too_short_new_key_is_refused(client):
    with pytest.raises(RotationError, match="32 caracteres"):
        rotate(get_settings(), "short")
    assert not (_data() / PENDING).exists()


def test_the_rotation_is_audited_without_the_keys(client, admin_headers):
    old_key = _key_file().read_text().strip()
    client.post("/api/settings/rotate-key", headers=admin_headers, json={"password": ADMIN["password"]})
    login = _login(client).json()["token"]
    rows = client.get("/api/audit", headers={"Authorization": f"Bearer {login}"}, params={"action": "secret"}).json()
    assert rows and rows[0]["action"] == "secret.rotate" and old_key not in str(rows)


# ---- a crash in the middle ---------------------------------------------------------------------------------------

def _simulate_commit_without_swap(new_secret):
    """Re-encrypt in the database like rotate() does, but 'crash' before the key file is replaced."""
    old = keyrotation.fernet_for(_key_file().read_text().strip())
    new = keyrotation.fernet_for(new_secret)
    (_data() / PENDING).write_text(new_secret)
    with session_scope() as db:
        for row in db.query(KV):
            row.value = keyrotation._reencrypt(row.value, old, new)


def _release_database():
    import app.db as db

    db._engine.dispose()


def test_a_crash_after_the_commit_is_completed_at_the_next_start(client, admin_headers):
    _configure(client, admin_headers)
    new_secret = "n" * 48
    _simulate_commit_without_swap(new_secret)
    old_text = _key_file().read_text()
    _release_database()
    assert recover_pending(_data()) == "finished"
    assert _key_file().read_text().strip() == new_secret and _key_file().read_text() != old_text and not (_data() / PENDING).exists()
    assert decrypt_json(_raw_kv())["tmdb_api_key"] == TMDB


def test_a_crash_before_the_commit_is_undone(client, admin_headers):
    _configure(client, admin_headers)
    (_data() / PENDING).write_text("n" * 48)               # written, but the database was never touched
    before, old = _raw_kv(), _key_file().read_text()
    _release_database()
    assert recover_pending(_data()) == "undone"
    assert _key_file().read_text() == old and _raw_kv() == before and not (_data() / PENDING).exists()


def test_nothing_pending_is_nothing_to_do(client):
    assert recover_pending(_data()) is None


def test_a_pending_file_that_matches_nothing_is_left_alone(client, admin_headers):
    _configure(client, admin_headers)
    (_data() / PENDING).write_text("n" * 48)
    _simulate_garbled = keyrotation.fernet_for("x" * 48)
    with session_scope() as db:
        db.get(KV, "app").value = _simulate_garbled.encrypt(b"{}").decode()             # opens with neither key
    (_data() / KEY_FILE).write_text("o" * 48)
    _release_database()
    assert recover_pending(_data()) is None and (_data() / PENDING).exists()


def test_the_app_starts_on_the_recovered_key(tmp_path, monkeypatch):
    monkeypatch.setenv("AUR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUR_BOOTSTRAP_ADMIN_EMAIL", ADMIN["email"])
    monkeypatch.setenv("AUR_BOOTSTRAP_ADMIN_PASSWORD", ADMIN["password"])
    monkeypatch.setenv("AUR_WORKERS", "1")
    get_settings.cache_clear()
    from app.config import Settings
    from app.main import create_app

    with TestClient(create_app(Settings())) as first:
        token = first.post("/api/auth/login", json=ADMIN).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        first.put("/api/settings/general", headers=headers, json={"tmdb_api_key": TMDB})
        new_secret = "r" * 48
        _simulate_commit_without_swap(new_secret)           # cut short right after the commit
    with TestClient(create_app(Settings())) as second:      # the lifespan runs recover_pending first
        assert (get_settings().data_dir / KEY_FILE).read_text().strip() == new_secret
        token = second.post("/api/auth/login", json=ADMIN).json()["token"]
        assert second.get("/api/settings", headers={"Authorization": f"Bearer {token}"}).json()["tmdb_configured"] is True
    get_settings.cache_clear()
    assert os.path.exists(tmp_path / "data" / KEY_FILE)
