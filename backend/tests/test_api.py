import shutil
import subprocess
import time

import httpx
import pytest
import respx

from tests.conftest import ADMIN

CONFIG_TEXT = """
config = {
  'DEFAULT': {'tmdb_api': 'TMDB_API', 'imgbb_api': 'IMGBB_API'},
  'TRACKERS': {
    'default_trackers': 'FAKE',
    'FAKE': {'announce_url': 'https://fake.example/announce/secretpasskey', 'api_key': 'secret-api-key-123',
             'signature': '[center]seed[/center]'},
    'EMPTY': {'announce_url': 'https://e.example/announce/YOUR_PASSKEY', 'api_key': 'API_KEY'},
  },
}
"""


def test_requires_auth(client):
    assert client.get("/api/jobs").status_code == 401
    assert client.get("/api/settings").status_code == 401


def test_login(client):
    assert client.post("/api/auth/login", json={**ADMIN, "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "no@one.io", "password": "x"}).status_code == 401
    ok = client.post("/api/auth/login", json=ADMIN)
    assert ok.status_code == 200 and ok.json()["user"]["role"] == "admin"


def test_regular_user_cannot_touch_settings(client, admin_headers):
    resp = client.post(
        "/api/users", headers=admin_headers,
        json={"email": "u@example.com", "password": "a-long-password-1"},
    )
    assert resp.status_code == 201
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    user = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/settings", headers=user).status_code == 403
    assert client.get("/api/trackers", headers=user).status_code == 200


def test_import_masks_secrets(client, admin_headers):
    resp = client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG_TEXT})
    assert resp.status_code == 200
    body = resp.json()
    assert body["imported_trackers"] == ["FAKE"] and "EMPTY" in body["skipped"]
    for text in (resp.text, client.get("/api/settings", headers=admin_headers).text):
        assert "secret-api-key-123" not in text and "secretpasskey" not in text
    assert client.get("/api/trackers", headers=admin_headers).json() == ["FAKE"]


def test_import_rejects_code(client, admin_headers):
    evil = "config = __import__('os').getcwd()"
    resp = client.post("/api/settings/import", headers=admin_headers, json={"content": evil})
    assert resp.status_code == 422


def test_job_validation(client, admin_headers, tmp_path):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG_TEXT})
    base = {"trackers": ["FAKE"]}
    outside = tmp_path / "outside.mkv"
    outside.write_bytes(b"x")
    for source in (str(outside), "file:///etc/passwd", "http://127.0.0.1/x", "ftp://x.example/y"):
        resp = client.post("/api/jobs", headers=admin_headers, json={**base, "source": source})
        assert resp.status_code == 422, source
    resp = client.post("/api/jobs", headers=admin_headers, json={"trackers": ["NOPE"], "source": "http://8.8.8.8/x"})
    assert resp.status_code == 422


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg needed to make a sample video")
@respx.mock
def test_dry_run_path_job_end_to_end(client, admin_headers, tmp_path):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG_TEXT})
    respx.get("https://fake.example/api/torrents/filter").mock(return_value=httpx.Response(200, json={"data": []}))

    media = tmp_path / "data" / "media"
    media.mkdir(parents=True, exist_ok=True)
    video = media / "Some.Movie.2020.1080p.WEB-DL.H.264-GRP.mkv"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=10", str(video)],
        check=True, capture_output=True,
    )

    resp = client.post(
        "/api/jobs", headers=admin_headers,
        json={"source": str(video), "trackers": ["FAKE"], "dry_run": True, "review": False},
    )
    assert resp.status_code == 201
    job_id = resp.json()["id"]

    job = {}
    for _ in range(60):
        job = client.get(f"/api/jobs/{job_id}", headers=admin_headers).json()
        if job["status"] in {"done", "failed", "cancelled"}:
            break
        time.sleep(0.5)
    events = client.get(f"/api/jobs/{job_id}/events", headers=admin_headers).json()
    assert job["status"] == "done", (job["error"], [e["message"] for e in events])
    assert job["release"]["name"].startswith("Some.Movie.2020.1080p")
    assert job["results"][0]["tracker"] == "FAKE" and job["results"][0]["ok"]
    from app import jobs as jobs_db

    tag = jobs_db.job_tag(jobs_db.get_job(job_id))
    assert (tmp_path / "data" / "work" / tag / "torrents").is_dir()
