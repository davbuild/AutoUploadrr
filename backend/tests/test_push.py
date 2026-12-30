import base64
import json

import http_ece
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app import jobs, push
from app.db import session_scope
from app.guards import InvalidSource
from app.orm import KV, PushSubscription

FCM = "https://fcm.googleapis.com/fcm/send/abc123"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _browser_keys():
    """What a browser generates when it subscribes: a P-256 key pair and a 16-byte auth secret."""
    private = ec.generate_private_key(ec.SECP256R1())
    public = private.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    auth = b"0123456789abcdef"
    return private, _b64(public), _b64(auth), auth


def _subscription(client, headers, endpoint=FCM):
    _, p256dh, auth, _ = _browser_keys()
    return client.post("/api/push/subscribe", headers=headers, json={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}})


@pytest.fixture
def fresh_user(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


# ---- the key -------------------------------------------------------------------------------------------------------

def test_the_public_key_is_a_valid_p256_point_and_stays_the_same(client, admin_headers):
    first = client.get("/api/push/key", headers=admin_headers).json()["key"]
    raw = base64.urlsafe_b64decode(first + "=" * (-len(first) % 4))
    assert len(raw) == 65 and raw[0] == 4                      # an uncompressed P-256 point
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
    assert client.get("/api/push/key", headers=admin_headers).json()["key"] == first


def test_the_private_key_is_stored_encrypted(client, admin_headers):
    client.get("/api/push/key", headers=admin_headers)
    with session_scope() as db:
        stored = db.get(KV, push.VAPID_KEY).value
    assert "BEGIN" not in stored and "PRIVATE" not in stored


# ---- which addresses are accepted ------------------------------------------------------------------------------------

@pytest.mark.parametrize("endpoint", [
    "http://fcm.googleapis.com/fcm/send/x",                       # not https
    "https://localhost/push", "https://127.0.0.1/push", "https://192.168.1.5/push",
    "https://evil.example/push", "https://fcm.googleapis.com.evil.example/push", "https://notfcm.googleapis.com.example/push",
    "https://user:pass@fcm.googleapis.com/x", "ftp://fcm.googleapis.com/x",
])
def test_only_known_push_services_are_accepted(endpoint):
    with pytest.raises(InvalidSource):
        push.check_endpoint(endpoint)


@pytest.mark.parametrize("endpoint", [
    "https://updates.push.services.mozilla.com/wpush/v2/abc", "https://wns2-par02p.notify.windows.com/w/?token=abc", "https://web.push.apple.com/abc",
])
def test_the_usual_push_services_are_accepted(endpoint, monkeypatch):
    monkeypatch.setattr("app.guards.socket.getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))])
    assert push.check_endpoint(endpoint) == endpoint


def test_an_allowed_name_that_resolves_to_a_private_address_is_refused(monkeypatch):
    monkeypatch.setattr("app.guards.socket.getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("10.0.0.5", 443))])
    with pytest.raises(InvalidSource):
        push.check_endpoint(FCM)


# ---- subscribing -------------------------------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    monkeypatch.setattr("app.guards.socket.getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))])


@pytest.fixture(autouse=True)
def no_real_push(monkeypatch):
    """A test must never reach a real push service."""
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to send a real web push")

    monkeypatch.setattr("requests.post", refuse)


def test_subscribing_lists_and_unsubscribing_removes_the_device(client, admin_headers):
    assert _subscription(client, admin_headers).status_code == 204
    devices = client.get("/api/push/devices", headers=admin_headers).json()
    assert len(devices) == 1 and devices[0]["endpoint"] == FCM
    assert client.post("/api/push/unsubscribe", headers=admin_headers, json={"endpoint": FCM}).status_code == 204
    assert client.get("/api/push/devices", headers=admin_headers).json() == []


def test_the_same_browser_subscribing_twice_is_one_device(client, admin_headers):
    _subscription(client, admin_headers)
    _subscription(client, admin_headers)
    assert len(client.get("/api/push/devices", headers=admin_headers).json()) == 1


def test_one_person_cannot_remove_anothers_device(client, admin_headers, fresh_user):
    _subscription(client, admin_headers)
    client.post("/api/push/unsubscribe", headers=fresh_user, json={"endpoint": FCM})
    assert len(client.get("/api/push/devices", headers=admin_headers).json()) == 1
    assert client.get("/api/push/devices", headers=fresh_user).json() == []


def test_the_number_of_devices_is_capped(client, admin_headers):
    for n in range(push.MAX_PER_USER):
        assert _subscription(client, admin_headers, f"https://fcm.googleapis.com/fcm/send/{n}").status_code == 204
    assert _subscription(client, admin_headers, "https://fcm.googleapis.com/fcm/send/extra").status_code == 409


def test_bad_subscriptions_are_refused(client, admin_headers):
    assert _subscription(client, admin_headers, "https://evil.example/x").status_code == 422
    assert client.post("/api/push/subscribe", headers=admin_headers, json={"endpoint": FCM, "keys": {"p256dh": "x", "auth": "y"}}).status_code == 422


def test_push_needs_a_login_and_refuses_api_tokens(client, admin_headers):
    assert client.get("/api/push/key").status_code == 401
    assert client.post("/api/push/test").status_code == 401
    token = client.post("/api/tokens", headers=admin_headers, json={"name": "x"}).json()["token"]
    assert client.get("/api/push/key", headers={"Authorization": f"Bearer {token}"}).status_code == 403


def test_deleting_a_user_forgets_their_devices(client, admin_headers, fresh_user):
    _subscription(client, fresh_user)
    users = client.get("/api/users", headers=admin_headers).json()
    uid = next(u["id"] for u in users if u["email"] == "u@example.com")
    client.delete(f"/api/users/{uid}", headers=admin_headers)
    with session_scope() as db:
        assert db.query(PushSubscription).count() == 0


# ---- sending -----------------------------------------------------------------------------------------------------------

def test_a_real_push_is_signed_and_can_be_decrypted_by_the_browser(client, admin_headers, monkeypatch):
    private, p256dh, auth, auth_raw = _browser_keys()
    client.post("/api/push/subscribe", headers=admin_headers, json={"endpoint": FCM, "keys": {"p256dh": p256dh, "auth": auth}})
    seen = {}

    class Reply:
        status_code = 201
        text = ""
        headers: dict = {}

    def fake_post(url, data=None, headers=None, **kwargs):
        seen.update(url=url, data=data, headers=headers)
        return Reply()

    monkeypatch.setattr("requests.post", fake_post)
    out = client.post("/api/push/test", headers=admin_headers)
    assert out.status_code == 200 and out.json() == {"sent": 1, "failed": 0, "removed": 0}
    assert seen["url"] == FCM and seen["headers"]["content-encoding"] == "aes128gcm"
    scheme, _, rest = seen["headers"]["authorization"].partition(" ")
    assert scheme.lower() == "vapid" and "t=" in rest and f"k={client.get('/api/push/key', headers=admin_headers).json()['key']}" in rest
    shown = json.loads(http_ece.decrypt(seen["data"], private_key=private, auth_secret=auth_raw, version="aes128gcm"))
    assert shown["body"] == "Los avisos funcionan en este dispositivo." and shown["url"] == "/"


def test_a_subscription_the_push_service_says_is_gone_is_forgotten(client, admin_headers, monkeypatch):
    _subscription(client, admin_headers)
    monkeypatch.setattr(push, "_send_one", lambda *a: 410)
    out = client.post("/api/push/test", headers=admin_headers)
    assert out.json() == {"sent": 0, "failed": 1, "removed": 1}
    assert client.get("/api/push/devices", headers=admin_headers).json() == []


def test_a_temporary_failure_keeps_the_subscription(client, admin_headers, monkeypatch):
    _subscription(client, admin_headers)
    monkeypatch.setattr(push, "_send_one", lambda *a: 503)
    assert client.post("/api/push/test", headers=admin_headers).json() == {"sent": 0, "failed": 1, "removed": 0}
    assert len(client.get("/api/push/devices", headers=admin_headers).json()) == 1


def test_the_test_needs_a_device(client, admin_headers):
    assert client.post("/api/push/test", headers=admin_headers).status_code == 404


def test_payload_text_per_event():
    job = {"id": 7, "source": "/m/x.mkv", "release": {"meta": {"title": "Dune", "year": 2021}}, "error": "boom"}
    assert push.payload("review", job) == {"title": "Listo para revisar", "body": "Dune (2021)", "url": "/jobs/7", "tag": "job-7-review"}
    assert push.payload("done", job)["title"] == "Trabajo completado"
    failed = push.payload("failed", job, {"error": "no space left"})
    assert failed["title"] == "Trabajo fallido" and failed["body"] == "Dune (2021): no space left"
    assert push.payload("done", {"id": 8, "source": "/m/y.mkv"})["body"] == "/m/y.mkv"


async def test_a_job_event_reaches_its_owner_and_the_administrators_only(client, admin_headers, fresh_user, monkeypatch):
    client.post("/api/users", headers=admin_headers, json={"email": "other@example.com", "password": "a-long-password-1"})
    other = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"email": "other@example.com", "password": "a-long-password-1"}).json()["token"]}
    _subscription(client, admin_headers, "https://fcm.googleapis.com/fcm/send/admin")
    _subscription(client, fresh_user, "https://fcm.googleapis.com/fcm/send/owner")
    _subscription(client, other, "https://fcm.googleapis.com/fcm/send/other")
    owner_id = next(u["id"] for u in client.get("/api/users", headers=admin_headers).json() if u["email"] == "u@example.com")
    job_id = jobs.new_job(created_by=owner_id, source="/m/x.mkv", trackers=["EMU"])
    reached = []
    monkeypatch.setattr(push, "_send_one", lambda endpoint, *a: reached.append(endpoint))
    await push.notify_job(job_id, "done")
    assert sorted(reached) == ["https://fcm.googleapis.com/fcm/send/admin", "https://fcm.googleapis.com/fcm/send/owner"]


async def test_nobody_subscribed_means_nothing_is_sent(client, monkeypatch):
    job_id = jobs.new_job(created_by=1, source="/m/x.mkv", trackers=["EMU"])
    monkeypatch.setattr(push, "_send_one", lambda *a: pytest.fail("nothing should be sent"))
    await push.notify_job(job_id, "done")


# ---- the files the browser needs ---------------------------------------------------------------------------------------

def test_the_service_worker_and_manifest_are_served_as_the_browser_expects(client, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.main import mount_frontend
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html></html>")
    (dist / "sw.js").write_text("self.addEventListener('push', () => {});")
    (dist / "manifest.webmanifest").write_text('{"name": "x"}')
    bare = FastAPI()
    mount_frontend(bare, dist)
    page = TestClient(bare)
    worker = page.get("/sw.js")
    assert worker.status_code == 200 and "javascript" in worker.headers["content-type"] and worker.headers["cache-control"] == "no-cache"
    manifest = page.get("/manifest.webmanifest")
    assert manifest.status_code == 200 and manifest.headers["content-type"].startswith("application/manifest+json")
    assert "<html>" in page.get("/jobs/3").text                                                      # client routes still get the app
    csp = client.get("/api/health").headers["content-security-policy"]
    assert "script-src 'self'" in csp and "worker-src" not in csp                                    # workers fall back to script-src 'self'
