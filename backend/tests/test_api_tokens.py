import base64
import hashlib

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.orm import ApiToken

CONFIG = "config = {'TRACKERS': {'T': {'announce_url': 'https://t.example/a/pk', 'api_key': 'k'}, 'U': {'announce_url': 'https://u.example/a/pk', 'api_key': 'k'}}}"


def _token(client, headers, name="sonarr") -> dict:
    out = client.post("/api/tokens", headers=headers, json={"name": name})
    assert out.status_code == 201, out.text
    return out.json()


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _media(name="Some.Movie.2020.1080p.WEB-DL.H.264-GRP.mkv"):
    folder = get_settings().upload_root
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"x" * 100)
    return path


# ---- tokens --------------------------------------------------------------------------------------------------------

def test_a_token_is_shown_once_and_only_its_digest_is_stored(client, admin_headers):
    made = _token(client, admin_headers)
    token = made["token"]
    assert token.startswith("aur_") and len(token) > 40 and made["prefix"] == token[:8]
    listed = client.get("/api/tokens", headers=admin_headers)
    assert [t["name"] for t in listed.json()] == ["sonarr"] and token not in listed.text and "token_hash" not in listed.text
    with session_scope() as db:
        row = db.scalar(select(ApiToken))
    assert row.token_hash == hashlib.sha256(token.encode()).hexdigest() and token not in (row.token_hash, row.prefix, row.name)


def test_tokens_are_distinct_limited_in_number_and_named(client, admin_headers):
    assert _token(client, admin_headers, "a")["token"] != _token(client, admin_headers, "b")["token"]
    for bad in ({"name": ""}, {"name": "x" * 61}, {}):
        assert client.post("/api/tokens", headers=admin_headers, json=bad).status_code == 422
    for n in range(18):
        _token(client, admin_headers, f"t{n}")
    assert client.post("/api/tokens", headers=admin_headers, json={"name": "one too many"}).status_code == 409


def test_a_token_authenticates_in_every_form_the_arr_apps_can_send(client, admin_headers):
    token = _token(client, admin_headers)["token"]
    basic = base64.b64encode(f"anyone:{token}".encode()).decode()
    for headers in (_bearer(token), {"X-Api-Key": token}, {"Authorization": f"Basic {basic}"}):
        assert client.get("/api/jobs", headers=headers).status_code == 200, headers


def test_wrong_or_revoked_tokens_are_refused(client, admin_headers):
    made = _token(client, admin_headers)
    for headers in (_bearer("aur_" + "x" * 43), _bearer("aur_"), {"X-Api-Key": "nope"},
                    {"Authorization": "Basic !!!not-base64"}, {"Authorization": "Basic " + base64.b64encode(b"user:").decode()}):
        assert client.get("/api/jobs", headers=headers).status_code == 401, headers
    assert client.delete(f"/api/tokens/{made['id']}", headers=admin_headers).status_code == 204
    assert client.get("/api/jobs", headers=_bearer(made["token"])).status_code == 401
    assert client.delete(f"/api/tokens/{made['id']}", headers=admin_headers).status_code == 404


def test_a_token_can_only_create_and_read_jobs_even_for_an_admin(client, admin_headers):
    token = _token(client, admin_headers)["token"]
    auth = _bearer(token)
    for method, path in (("get", "/api/settings"), ("put", "/api/settings/general"), ("get", "/api/users"), ("get", "/api/auth/me"),
                         ("post", "/api/jobs/1/approve"), ("post", "/api/settings/backups"), ("get", "/api/stats"),
                         ("post", "/api/tokens"), ("get", "/api/tokens"), ("get", "/api/jobs/1/events")):
        response = getattr(client, method)(path, headers=auth)
        assert response.status_code == 403, (method, path, response.status_code)
        assert "solo sirve para crear y consultar trabajos" in response.json()["detail"]


def test_tokens_cannot_mint_or_list_tokens_but_a_login_can(client, admin_headers):
    token = _token(client, admin_headers)["token"]
    assert client.post("/api/tokens", headers=_bearer(token), json={"name": "sneaky"}).status_code == 403
    assert client.get("/api/tokens", headers=_bearer(token)).status_code == 403
    assert client.get("/api/tokens").status_code == 401


def test_each_person_sees_and_revokes_only_their_own_tokens(client, admin_headers):
    mine = _token(client, admin_headers)
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    login = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    user = _bearer(login)
    assert client.get("/api/tokens", headers=user).json() == []
    theirs = client.post("/api/tokens", headers=user, json={"name": "theirs"}).json()
    assert client.delete(f"/api/tokens/{mine['id']}", headers=user).status_code == 404
    assert [t["name"] for t in client.get("/api/tokens", headers=admin_headers).json()] == ["sonarr"]
    assert client.get("/api/jobs", headers=_bearer(mine["token"])).status_code == 200
    assert client.get("/api/jobs", headers=_bearer(theirs["token"])).status_code == 200


def test_a_token_acts_as_its_owner_and_not_more(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    login = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    token = client.post("/api/tokens", headers=_bearer(login), json={"name": "mine"}).json()["token"]
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    admins = client.post("/api/jobs", headers=admin_headers, json={"source": str(_media("a.mkv")), "trackers": ["T"], "dry_run": True}).json()["id"]
    mine = client.post("/api/jobs", headers=_bearer(token), json={"source": str(_media("b.mkv")), "trackers": ["T"], "dry_run": True})
    assert mine.status_code == 201
    assert [j["id"] for j in client.get("/api/jobs", headers=_bearer(token)).json()] == [mine.json()["id"]]
    assert client.get(f"/api/jobs/{admins}", headers=_bearer(token)).status_code == 404


def test_last_use_is_recorded_and_deleting_the_user_removes_their_tokens(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    login = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    made = client.post("/api/tokens", headers=_bearer(login), json={"name": "mine"}).json()
    assert client.get("/api/tokens", headers=_bearer(login)).json()[0]["last_used_at"] is None
    client.get("/api/jobs", headers=_bearer(made["token"]))
    assert client.get("/api/tokens", headers=_bearer(login)).json()[0]["last_used_at"] is not None
    users = client.get("/api/users", headers=admin_headers).json()
    user_id = next(u["id"] for u in users if u["email"] == "u@example.com")
    assert client.delete(f"/api/users/{user_id}", headers=admin_headers).status_code == 204
    assert client.get("/api/jobs", headers=_bearer(made["token"])).status_code == 401
    with session_scope() as db:
        assert db.scalar(select(ApiToken)) is None
