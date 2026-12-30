from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import sessions
from app.db import session_scope
from app.orm import UserSession, utcnow
from app.security import create_token
from tests.conftest import ADMIN

CSRF = {"X-AUR-CSRF": "1"}
CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
FIREFOX = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0"


def _login(client, agent=CHROME, **extra):
    out = client.post("/api/auth/login", json={**ADMIN, **extra}, headers={"User-Agent": agent})
    assert out.status_code == 200, out.text
    return {"Authorization": f"Bearer {out.json()['token']}"}


def _rows():
    with session_scope() as db:
        return list(db.scalars(select(UserSession)))


# ---- recognising a device ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("agent, expected", [
    (CHROME, "Chrome en Windows"), (FIREFOX, "Firefox en Windows"),
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15", "Safari en macOS"),
    ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/124.0 Mobile Safari/537.36", "Chrome en Android"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1", "Safari en iOS"),
    (CHROME + " Edg/124.0", "Edge en Windows"),
    ("curl/8.5.0", "Script (curl)"), ("python-httpx/0.27", "Script (Python)"), ("Sonarr/4.0.1", "Script (Sonarr)"),
    ("", "Desconocido"), ("Mozilla/5.0 (X11; Linux x86_64)", "Linux"), ("Weird<Agent>/1.0!!", "WeirdAgent/1.0"),
])
def test_describe_agent(agent, expected):
    assert sessions.describe_agent(agent) == expected


# ---- every login is a session ------------------------------------------------------------------------------------

def test_logging_in_records_where_and_when(client):
    _login(client)
    [row] = _rows()
    assert row.agent == CHROME and row.ip and row.expires_at.replace(tzinfo=None) > utcnow().replace(tzinfo=None)


def test_the_token_carries_the_session_id(client):
    import jwt as pyjwt

    token = _login(client)["Authorization"].split()[1]
    claims = pyjwt.decode(token, options={"verify_signature": False})
    assert claims["jti"] == _rows()[0].id


def test_the_list_shows_my_logins_and_marks_the_current_one(client):
    first, second = _login(client, CHROME), _login(client, FIREFOX)
    listing = client.get("/api/sessions", headers=second).json()
    assert {(s["device"], s["current"]) for s in listing} == {("Firefox en Windows", True), ("Chrome en Windows", False)}
    assert all({"id", "ip", "created_at", "last_seen_at"} <= s.keys() for s in listing)
    assert {s["current"] for s in client.get("/api/sessions", headers=first).json() if s["device"].startswith("Chrome")} == {True}


def test_each_person_sees_only_their_own(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    other = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    assert len(client.get("/api/sessions", headers={"Authorization": f"Bearer {other}"}).json()) == 1
    mine = client.get("/api/sessions", headers=admin_headers).json()
    assert len(mine) == 1 and mine[0]["current"] is True


# ---- ending them ------------------------------------------------------------------------------------------------

def test_ending_one_session_kills_that_token_at_once(client):
    keep, drop = _login(client), _login(client, FIREFOX)
    victim = next(s for s in client.get("/api/sessions", headers=keep).json() if not s["current"])
    assert client.delete(f"/api/sessions/{victim['id']}", headers=keep).status_code == 204
    assert client.get("/api/auth/me", headers=drop).status_code == 401
    assert client.get("/api/auth/me", headers=keep).status_code == 200


def test_ending_the_current_session_signs_this_browser_out(browser):
    browser.post("/api/auth/login", json=ADMIN)
    own = browser.get("/api/sessions").json()[0]["id"]
    out = browser.delete(f"/api/sessions/{own}", headers=CSRF)
    assert out.status_code == 204 and "Max-Age=0" in out.headers["set-cookie"]
    assert browser.get("/api/auth/me").status_code == 401


def test_ending_everything_else_keeps_this_one(client):
    here = _login(client)
    others = [_login(client, FIREFOX), _login(client, "curl/8.5.0")]
    out = client.delete("/api/sessions/others", headers=here)
    assert out.status_code == 200 and out.json() == {"ended": 2}
    assert client.get("/api/auth/me", headers=here).status_code == 200
    assert all(client.get("/api/auth/me", headers=h).status_code == 401 for h in others)


def test_unknown_or_foreign_session_ids_are_a_404(client, admin_headers):
    assert client.delete("/api/sessions/" + "0" * 32, headers=admin_headers).status_code == 404
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    other = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]}
    theirs = client.get("/api/sessions", headers=other).json()[0]["id"]
    assert client.delete(f"/api/sessions/{theirs}", headers=admin_headers).status_code == 404
    assert client.get("/api/auth/me", headers=other).status_code == 200


def test_logging_out_deletes_the_session_behind_a_bearer_token_too(client):
    headers = _login(client)
    assert client.post("/api/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/auth/me", headers=headers).status_code == 401 and _rows() == []


# ---- what ends sessions on its own -------------------------------------------------------------------------------

def test_an_expired_session_stops_working_and_is_cleaned_up(client):
    headers = _login(client)
    with session_scope() as db:
        db.query(UserSession).update({UserSession.expires_at: utcnow() - timedelta(minutes=1)})
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    assert _rows() == []


def test_pruning_removes_only_the_expired(client):
    _login(client)
    _login(client)
    with session_scope() as db:
        first = db.scalars(select(UserSession)).first()
        first.expires_at = utcnow() - timedelta(days=1)
    assert sessions.prune_expired() == 1 and len(_rows()) == 1


def test_a_token_without_a_session_id_is_refused(client):
    token = create_token(1, "admin", "x", "")
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_a_token_for_a_session_that_never_existed_is_refused(client, admin_headers):
    from app.orm import User

    with session_scope() as db:
        user = db.get(User, 1)
        forged = create_token(user.id, user.role, user.password_hash, "f" * 32)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_changing_the_password_ends_every_other_login_and_keeps_the_current_one(browser):
    browser.post("/api/auth/login", json=ADMIN)
    elsewhere = TestClient(browser.app)
    other = {"Authorization": "Bearer " + elsewhere.post("/api/auth/login", json=ADMIN).json()["token"]}
    out = browser.post("/api/auth/password", headers=CSRF, json={"current_password": ADMIN["password"], "new_password": "another-long-password-2"})
    assert out.status_code == 200
    assert browser.get("/api/auth/me").status_code == 200 and elsewhere.get("/api/auth/me", headers=other).status_code == 401
    assert len(_rows()) == 1


def test_deleting_a_user_removes_their_sessions(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"})
    uid = next(u["id"] for u in client.get("/api/users", headers=admin_headers).json() if u["email"] == "u@example.com")
    client.delete(f"/api/users/{uid}", headers=admin_headers)
    assert all(r.user_id != uid for r in _rows())


# ---- admin and access ---------------------------------------------------------------------------------------------

def test_an_admin_can_end_all_of_someones_logins(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    logins = [{"Authorization": "Bearer " + client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]} for _ in range(2)]
    uid = next(u["id"] for u in client.get("/api/users", headers=admin_headers).json() if u["email"] == "u@example.com")
    out = client.delete(f"/api/users/{uid}/sessions", headers=admin_headers)
    assert out.status_code == 200 and out.json() == {"ended": 2}
    assert all(client.get("/api/auth/me", headers=h).status_code == 401 for h in logins)
    assert client.delete("/api/users/999/sessions", headers=admin_headers).status_code == 404
    assert any(r["action"] == "session.revoke_all" for r in client.get("/api/audit", headers=admin_headers).json())


def test_an_admin_ending_their_own_keeps_the_current_one(client, admin_headers):
    _login(client, FIREFOX)
    out = client.delete("/api/users/1/sessions", headers=admin_headers)
    assert out.json() == {"ended": 1} and client.get("/api/auth/me", headers=admin_headers).status_code == 200


def test_access_rules(client, admin_headers):
    assert client.get("/api/sessions").status_code == 401
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    user = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]}
    assert client.delete("/api/users/1/sessions", headers=user).status_code == 403
    api_token = client.post("/api/tokens", headers=admin_headers, json={"name": "x"}).json()["token"]
    assert client.get("/api/sessions", headers={"Authorization": f"Bearer {api_token}"}).status_code == 403
