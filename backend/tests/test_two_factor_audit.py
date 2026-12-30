import sqlite3

import pytest
from sqlalchemy import select

from app import totp
from app.api import auth as auth_api
from app.config import Settings
from app.db import init_db, session_scope
from app.orm import AuditEntry, User
from app.security import decrypt_json
from tests.conftest import ADMIN

# RFC 6238 appendix B, SHA-1, secret "12345678901234567890" (base32 below), 8 digits there; we use the last 6
RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _now_code(secret):
    return totp._code(secret, totp.current_step())


def _next_code(secret):
    return totp._code(secret, totp.current_step() + 1)


@pytest.fixture(autouse=True)
def fresh_limiter():
    auth_api.limiter._failures.clear()
    yield
    auth_api.limiter._failures.clear()


def _enroll(client, headers):
    setup = client.post("/api/auth/2fa/setup", headers=headers).json()
    done = client.post("/api/auth/2fa/enable", headers=headers, json={"code": _now_code(setup["secret"])})
    assert done.status_code == 200, done.text
    return setup["secret"], done.json()["recovery_codes"]


def _login(client, code=None, **kw):
    body = {**ADMIN, **({"code": code} if code is not None else {}), **kw}
    return client.post("/api/auth/login", json=body)


def _audit(client, headers, **params):
    out = client.get("/api/audit", headers=headers, params=params)
    assert out.status_code == 200, out.text
    return out.json()


# ---- the code algorithm ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("unix, expected", [(59, "287082"), (1111111109, "081804"), (1111111111, "050471"), (1234567890, "005924"), (2000000000, "279037")])
def test_codes_match_the_rfc_6238_test_vectors(unix, expected):
    assert totp._code(RFC_SECRET, unix // 30) == expected


def test_a_code_is_accepted_in_its_step_and_the_neighbours_but_not_further():
    now = 1_700_000_000.0
    step = totp.current_step(now)
    for offset, ok in ((-2, False), (-1, True), (0, True), (1, True), (2, False)):
        assert (totp.verify(RFC_SECRET, totp._code(RFC_SECRET, step + offset), now=now) is not None) is ok


def test_a_code_cannot_be_used_twice():
    now = 1_700_000_000.0
    code = totp._code(RFC_SECRET, totp.current_step(now))
    step = totp.verify(RFC_SECRET, code, now=now)
    assert step is not None and totp.verify(RFC_SECRET, code, step, now=now) is None


@pytest.mark.parametrize("code", ["", "12345", "1234567", "abcdef", "12 34 5", "١٢٣٤٥٦"])
def test_malformed_codes_are_refused(code):
    assert totp.verify(RFC_SECRET, code) is None


def test_spaces_inside_a_code_are_tolerated_as_authenticator_apps_show_them():
    code = _now_code(RFC_SECRET)
    assert totp.verify(RFC_SECRET, f"{code[:3]} {code[3:]}") is not None


def test_secrets_and_recovery_codes_are_random_and_well_formed():
    assert totp.new_secret() != totp.new_secret() and len(totp.new_secret()) == 32
    codes = totp.new_recovery_codes()
    assert len(set(codes)) == totp.RECOVERY_COUNT and all(len(c) == 11 and c[5] == "-" for c in codes)
    assert totp.use_recovery([totp.hash_recovery(c) for c in codes], codes[0].upper().replace("-", " ")) is not None     # typed loosely
    assert totp.use_recovery([totp.hash_recovery(c) for c in codes], "aaaaa-aaaaa") is None


def test_the_provisioning_uri_names_the_app_and_account():
    uri = totp.otpauth_uri("ABC", "me@example.com")
    assert uri.startswith("otpauth://totp/AutoUploadrr:me%40example.com?secret=ABC") and "digits=6" in uri and "period=30" in uri


# ---- enrolling and signing in --------------------------------------------------------------------------------------

def test_without_two_factor_login_is_unchanged(client, admin_headers):
    out = _login(client)
    assert out.status_code == 200 and "token" in out.json() and out.json()["user"]["two_factor"] is False


def test_enrolling_needs_a_correct_code_and_gives_recovery_codes_once(client, admin_headers):
    setup = client.post("/api/auth/2fa/setup", headers=admin_headers).json()
    assert len(setup["secret"]) == 32 and setup["uri"].startswith("otpauth://totp/")
    assert client.get("/api/auth/2fa", headers=admin_headers).json() == {"enabled": False, "recovery_left": 0}
    wrong = client.post("/api/auth/2fa/enable", headers=admin_headers, json={"code": "000000"})
    assert wrong.status_code == 422
    assert _login(client).json().get("two_factor_required") is None                      # still not required: it was never confirmed
    done = client.post("/api/auth/2fa/enable", headers=admin_headers, json={"code": _now_code(setup["secret"])})
    assert done.status_code == 200 and len(done.json()["recovery_codes"]) == 8
    assert client.get("/api/auth/2fa", headers=admin_headers).json() == {"enabled": True, "recovery_left": 8}
    assert client.post("/api/auth/2fa/setup", headers=admin_headers).status_code == 409        # cannot overwrite a live secret
    assert client.post("/api/auth/2fa/enable", headers=admin_headers, json={"code": "123456"}).status_code == 409


def test_the_secret_is_stored_encrypted_and_recovery_codes_only_as_digests(client, admin_headers):
    secret, codes = _enroll(client, admin_headers)
    with session_scope() as db:
        user = db.scalar(select(User))
    assert secret not in user.totp_secret and decrypt_json(user.totp_secret) == secret
    assert not any(c in str(user.recovery_codes) for c in codes) and len(user.recovery_codes) == 8


def test_login_asks_for_the_code_and_hands_out_no_token_before_it(client, admin_headers):
    secret, _ = _enroll(client, admin_headers)
    first = _login(client)
    assert first.status_code == 200 and first.json() == {"two_factor_required": True}
    assert _login(client, "000000").status_code == 401
    good = _login(client, _next_code(secret))
    assert good.status_code == 200 and good.json()["user"]["two_factor"] is True
    assert client.get("/api/auth/me", headers=_bearer(good.json()["token"])).status_code == 200


def test_a_wrong_password_never_reveals_whether_two_factor_is_on(client, admin_headers):
    _enroll(client, admin_headers)
    out = _login(client, password="wrong-password-123")
    assert out.status_code == 401 and out.json()["detail"] == "Correo o contraseña incorrectos" and "two_factor_required" not in out.text


def test_the_same_code_does_not_work_twice(client, admin_headers):
    secret, _ = _enroll(client, admin_headers)
    code = _next_code(secret)
    assert _login(client, code).status_code == 200
    assert _login(client, code).status_code == 401


def test_the_enrolment_code_cannot_be_replayed_to_sign_in(client, admin_headers):
    setup = client.post("/api/auth/2fa/setup", headers=admin_headers).json()
    code = _now_code(setup["secret"])
    client.post("/api/auth/2fa/enable", headers=admin_headers, json={"code": code})
    assert _login(client, code).status_code == 401


def test_guessing_codes_locks_the_account_like_guessing_passwords(client, admin_headers):
    _enroll(client, admin_headers)
    for _ in range(5):
        assert _login(client, "000000").status_code == 401
    blocked = _login(client, "000000")
    assert blocked.status_code == 429
    assert _login(client).status_code == 429                               # even the right password waits


def test_recovery_codes_work_once_each(client, admin_headers):
    _, codes = _enroll(client, admin_headers)
    assert _login(client, codes[0]).status_code == 200
    assert _login(client, codes[0]).status_code == 401
    assert client.get("/api/auth/2fa", headers=_bearer(_login(client, codes[1]).json()["token"])).json()["recovery_left"] == 6
    assert _login(client, "zzzzz-zzzzz").status_code == 401


def test_disabling_needs_the_password_and_a_code(client, admin_headers):
    secret, codes = _enroll(client, admin_headers)
    def disable(**body):
        return client.post("/api/auth/2fa/disable", headers=admin_headers, json=body)

    assert disable(password="wrong-password-123", code=_next_code(secret)).status_code == 403
    assert disable(password=ADMIN["password"], code="000000").status_code == 403
    assert client.get("/api/auth/2fa", headers=admin_headers).json()["enabled"] is True
    assert disable(password=ADMIN["password"], code=codes[0]).status_code == 200              # a recovery code is enough
    assert client.get("/api/auth/2fa", headers=admin_headers).json() == {"enabled": False, "recovery_left": 0}
    assert _login(client).json().get("token")                                                  # back to password only
    assert disable(password=ADMIN["password"], code="123456").status_code == 409


def test_an_admin_can_remove_someone_elses_second_factor(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    _enroll(client, _bearer(token))
    uid = next(u["id"] for u in client.get("/api/users", headers=admin_headers).json() if u["email"] == "u@example.com")
    assert next(u for u in client.get("/api/users", headers=admin_headers).json() if u["id"] == uid)["two_factor"] is True
    assert client.delete(f"/api/users/{uid}/2fa", headers=_bearer(token)).status_code == 403
    assert client.delete(f"/api/users/{uid}/2fa", headers=admin_headers).status_code == 204
    assert client.delete("/api/users/999/2fa", headers=admin_headers).status_code == 404
    assert client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json().get("token")


def test_api_tokens_are_a_separate_credential_and_keep_working(client, admin_headers):
    _enroll(client, admin_headers)
    token = client.post("/api/tokens", headers=admin_headers, json={"name": "sonarr"}).json()["token"]
    assert client.get("/api/jobs", headers=_bearer(token)).status_code == 200
    assert client.post("/api/auth/2fa/setup", headers=_bearer(token)).status_code == 403


# ---- the audit log -------------------------------------------------------------------------------------------------

def test_sign_ins_good_and_bad_are_recorded_with_the_address(client, admin_headers):
    _login(client, password="wrong-password-123")
    _login(client)
    rows = _audit(client, admin_headers, action="login")
    assert [r["action"] for r in rows][:2] == ["login.ok", "login.failed"]
    assert rows[0]["user"] == ADMIN["email"] and rows[1]["user"] == ADMIN["email"] and rows[0]["ip"]
    assert "wrong-password-123" not in str(rows) and ADMIN["password"] not in str(rows)


def test_failed_logins_for_unknown_accounts_are_recorded_by_the_email_typed(client, admin_headers):
    client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "whatever-it-is"})
    row = _audit(client, admin_headers, action="login.failed")[0]
    assert row["user"] == "nobody@example.com" and "whatever-it-is" not in str(row)


def test_lockouts_and_second_factor_events_are_recorded(client, admin_headers):
    secret, codes = _enroll(client, admin_headers)
    _login(client, codes[0])
    for _ in range(6):
        _login(client, "000000")
    actions = [r["action"] for r in _audit(client, admin_headers, limit=50)]
    for wanted in ("2fa.enable", "login.ok", "login.code_failed", "login.locked"):
        assert wanted in actions, wanted
    assert next(r for r in _audit(client, admin_headers, action="login.ok"))["detail"] == "con código de recuperación"


def test_account_changes_are_recorded_against_who_did_them(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1", "role": "user"})
    uid = next(u["id"] for u in client.get("/api/users", headers=admin_headers).json() if u["email"] == "u@example.com")
    client.put(f"/api/users/{uid}/password", headers=admin_headers, json={"new_password": "another-long-password"})
    client.delete(f"/api/users/{uid}", headers=admin_headers)
    by_action = {r["action"]: r for r in _audit(client, admin_headers, limit=100)}
    for action in ("user.create", "user.password_reset", "user.delete"):
        assert by_action[action]["user"] == ADMIN["email"] and by_action[action]["target"] == "u@example.com", action
    assert by_action["user.create"]["detail"] == "rol user"
    assert "another-long-password" not in str(by_action)


def test_entries_survive_the_deletion_of_their_user(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    client.post("/api/tokens", headers=_bearer(token), json={"name": "mine"})
    uid = next(u["id"] for u in client.get("/api/users", headers=admin_headers).json() if u["email"] == "u@example.com")
    client.delete(f"/api/users/{uid}", headers=admin_headers)
    assert any(r["user"] == "u@example.com" and r["action"] == "token.create" for r in _audit(client, admin_headers, limit=100))


def test_settings_and_tracker_changes_name_what_changed_but_never_the_values(client, admin_headers):
    client.put("/api/settings/general", headers=admin_headers, json={"tmdb_api_key": "SECRET-TMDB-KEY-123", "screenshots": 6})
    client.put("/api/settings/trackers/T", headers=admin_headers,
               json={"base_url": "https://t.example", "api_key": "SECRET-TRACKER-KEY", "announce_url": "https://t.example/a/SECRETPASS"})
    client.delete("/api/settings/trackers/T", headers=admin_headers)
    rows = _audit(client, admin_headers, limit=100)
    text = str(rows)
    assert "SECRET" not in text
    assert {"settings.update", "tracker.create", "tracker.delete"} <= {r["action"] for r in rows}
    update = next(r for r in rows if r["action"] == "settings.update")
    assert "screenshots" in update["detail"] and "tmdb_api_key" in update["detail"]


def test_job_lifecycle_is_recorded_from_creation_to_approval(client, admin_headers):
    from app.config import get_settings

    client.post("/api/settings/import", headers=admin_headers, json={"content": "config = {'TRACKERS': {'T': {'announce_url': 'https://t.example/a/pk', 'api_key': 'k'}}}"})
    client.post("/api/queue/pause", headers=admin_headers)
    folder = get_settings().upload_root
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "a.mkv").write_bytes(b"x")
    job = client.post("/api/jobs", headers=admin_headers, json={"source": str(folder / "a.mkv"), "trackers": ["T"]}).json()
    client.post(f"/api/jobs/{job['id']}/cancel", headers=admin_headers)
    client.post(f"/api/jobs/{job['id']}/retry", headers=admin_headers)
    client.post(f"/api/jobs/{job['id']}/cancel", headers=admin_headers)
    client.delete(f"/api/jobs/{job['id']}", headers=admin_headers)
    client.post("/api/queue/resume", headers=admin_headers)
    actions = [r["action"] for r in _audit(client, admin_headers, limit=100)]
    for wanted in ("job.create", "job.cancel", "job.retry", "job.delete", "queue.pause", "queue.resume"):
        assert wanted in actions, wanted
    create = next(r for r in _audit(client, admin_headers, action="job.create"))
    assert create["target"] == f"#{job['id']}" and "a.mkv" in create["detail"] and create["user"] == ADMIN["email"]


def test_the_api_token_user_is_the_one_recorded(client, admin_headers):
    from app.config import get_settings

    client.post("/api/settings/import", headers=admin_headers, json={"content": "config = {'TRACKERS': {'T': {'announce_url': 'https://t.example/a/pk', 'api_key': 'k'}}}"})
    client.post("/api/queue/pause", headers=admin_headers)
    token = client.post("/api/tokens", headers=admin_headers, json={"name": "sonarr"}).json()["token"]
    folder = get_settings().upload_root
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "b.mkv").write_bytes(b"x")
    client.post("/api/jobs", headers=_bearer(token), json={"source": str(folder / "b.mkv"), "trackers": ["T"]})
    row = next(r for r in _audit(client, admin_headers, action="job.create"))
    assert "b.mkv" in row["detail"] and row["user"] == ADMIN["email"]


def test_the_audit_log_is_for_admins_only_and_can_be_filtered_and_paged(client, admin_headers):
    for n in range(5):
        client.post("/api/auth/login", json={"email": f"u{n}@example.com", "password": "whatever-it-is"})
    full = client.get("/api/audit", headers=admin_headers, params={"limit": 2, "offset": 1})
    assert full.status_code == 200 and len(full.json()) == 2 and int(full.headers["X-Total-Count"]) >= 5
    found = _audit(client, admin_headers, q="u3@example")
    assert len(found) == 1 and found[0]["user"] == "u3@example.com"
    assert _audit(client, admin_headers, q="%") == []                                          # % is a character, not a wildcard
    assert client.get("/api/audit", headers=admin_headers, params={"limit": 0}).status_code == 422
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    assert client.get("/api/audit", headers=_bearer(token)).status_code == 403
    assert client.get("/api/audit").status_code == 401
    api_token = client.post("/api/tokens", headers=admin_headers, json={"name": "x"}).json()["token"]
    assert client.get("/api/audit", headers=_bearer(api_token)).status_code == 403


def test_old_entries_are_pruned_and_writing_never_breaks_the_action(client, admin_headers, monkeypatch):
    from datetime import timedelta

    from app import audit
    from app.orm import utcnow

    with session_scope() as db:
        db.add(AuditEntry(at=utcnow() - timedelta(days=400), user_email="old", action="login.ok"))
        db.add(AuditEntry(at=utcnow() - timedelta(days=10), user_email="recent", action="login.ok"))
    assert audit.prune() == 1
    with session_scope() as db:
        assert {e.user_email for e in db.scalars(select(AuditEntry))} >= {"recent"} and "old" not in {e.user_email for e in db.scalars(select(AuditEntry))}

    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr("app.audit.session_scope", boom)
    assert client.post("/api/queue/pause", headers=admin_headers).status_code == 200                  # the action still worked


# ---- databases from before two-factor existed ---------------------------------------------------------------------

def test_an_existing_database_gets_the_two_factor_columns(tmp_path):
    data = tmp_path / "old"
    data.mkdir()
    conn = sqlite3.connect(data / "app.db")
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, password_hash TEXT, role TEXT, created_at TEXT)")
    conn.execute("INSERT INTO users (id, email, password_hash, role) VALUES (1, 'a@b.c', 'x', 'admin')")
    conn.commit()
    conn.close()
    init_db(Settings(data_dir=data))
    init_db(Settings(data_dir=data))
    with session_scope() as db:
        user = db.get(User, 1)
        assert (user.totp_enabled, user.totp_last_step, user.totp_secret, user.recovery_codes) == (False, 0, None, None)


# ---- the QR code ---------------------------------------------------------------------------------------------------

def test_setup_returns_a_qr_of_the_provisioning_uri_as_an_svg_data_uri(client, admin_headers):
    import xml.etree.ElementTree as ET
    from urllib.parse import unquote

    out = client.post("/api/auth/2fa/setup", headers=admin_headers).json()
    assert out["qr"].startswith("data:image/svg+xml;charset=utf-8,")
    svg = unquote(out["qr"].split(",", 1)[1])
    root = ET.fromstring(svg)                                                   # well-formed XML, not HTML
    assert root.tag.endswith("svg") and "#000" in svg and "#fff" in svg   # black on white whatever the page theme
    assert "<script" not in svg and "otpauth" not in svg and out["secret"] not in svg      # drawn, not written out in the clear


def test_the_qr_encodes_exactly_the_uri_and_changes_with_it():
    import segno

    from app import totp

    uri = totp.otpauth_uri("JBSWY3DPEHPK3PXP", "me@example.com")
    drawn = totp.qr_data_uri(uri)
    assert totp.qr_data_uri(uri) == drawn                                      # deterministic
    assert totp.qr_data_uri(totp.otpauth_uri("JBSWY3DPEHPK3PXQ", "me@example.com")) != drawn
    matrix = segno.make(uri, error="m").matrix
    assert len(matrix) > 21 and all(len(row) == len(matrix) for row in matrix)
