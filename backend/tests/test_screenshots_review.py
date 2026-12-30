import shutil
import subprocess

import httpx
import pytest
import respx

from app.config import get_settings
from app.db import session_scope
from app.orm import Job, JobStatus
from app.uploader.models import MediaKind, MediaMetadata, Release
from tests.test_api import CONFIG_TEXT

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg needed for the sample video")


def _job(client, admin_headers, *, dry_run=False, with_host=True) -> int:
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG_TEXT})
    if with_host:
        client.put("/api/settings/general", headers=admin_headers,
                   json={"image_hosts": [{"kind": "imgbb", "api_key": "hostkey"}]})
    folder = get_settings().data_dir / "media"
    folder.mkdir(parents=True, exist_ok=True)
    video = folder / "Movie.2020.1080p.WEB-DL.H.264-GRP.mkv"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=8:size=320x240:rate=10", str(video)],
                   check=True, capture_output=True)
    me = client.get("/api/auth/me", headers=admin_headers).json()
    release = Release(path=video, meta=MediaMetadata(kind=MediaKind.MOVIE, title="Movie", tmdb_id=1),
                      name="Movie.2020", screenshot_urls=["https://i/old1.png", "https://i/old2.png", "https://i/old3.png"])
    with session_scope() as db:
        job = Job(created_by=me["id"], source=str(video), output_path=str(video), trackers=["FAKE"],
                  status=JobStatus.AWAITING_REVIEW.value, stage="publish", dry_run=dry_run,
                  release=release.model_dump(mode="json"))
        db.add(job)
        db.flush()
        return job.id


@respx.mock
def test_new_screenshots_replace_the_old_ones(client, admin_headers):
    job_id = _job(client, admin_headers)
    counter = iter(range(100))
    route = respx.post("https://api.imgbb.com/1/upload").mock(
        side_effect=lambda req: httpx.Response(200, json={"success": True, "data": {"url": f"https://i.ibb.co/new{next(counter)}.png"}}))
    resp = client.post(f"/api/jobs/{job_id}/screenshots", headers=admin_headers, json={"count": 2})
    assert resp.status_code == 200, resp.text
    urls = resp.json()["release"]["screenshot_urls"]
    assert urls == ["https://i.ibb.co/new0.png", "https://i.ibb.co/new1.png"]
    assert route.call_count == 2


def test_random_frames_differ_between_requests(tmp_path):
    from app.uploader.screenshots import take_screenshots

    video = tmp_path / "v.mkv"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=30:size=320x240:rate=10", str(video)],
                   check=True, capture_output=True)
    first = [p.read_bytes() for p in take_screenshots(video, tmp_path / "a", 3, randomize=True)]
    second = [p.read_bytes() for p in take_screenshots(video, tmp_path / "b", 3, randomize=True)]
    assert first != second  # testsrc draws a running counter, so different frames give different bytes


def test_screenshots_need_a_host_a_real_upload_and_the_review_state(client, admin_headers):
    no_host = _job(client, admin_headers, with_host=False)
    assert client.post(f"/api/jobs/{no_host}/screenshots", headers=admin_headers, json={}).status_code == 409
    client.post(f"/api/jobs/{no_host}/cancel", headers=admin_headers)
    assert client.post(f"/api/jobs/{no_host}/screenshots", headers=admin_headers, json={}).status_code == 409

    dry = _job(client, admin_headers, dry_run=True)
    resp = client.post(f"/api/jobs/{dry}/screenshots", headers=admin_headers, json={})
    assert resp.status_code == 409 and "dry-run" in resp.json()["detail"]
    assert client.post(f"/api/jobs/{dry}/screenshots", headers=admin_headers, json={"count": 99}).status_code == 422


@respx.mock
def test_host_failure_is_a_clean_502_and_keeps_the_old_shots(client, admin_headers):
    job_id = _job(client, admin_headers)
    respx.post("https://api.imgbb.com/1/upload").mock(return_value=httpx.Response(400, json={"error": {"message": "bad key"}}))
    resp = client.post(f"/api/jobs/{job_id}/screenshots", headers=admin_headers, json={"count": 1})
    assert resp.status_code == 502 and "bad key" in resp.json()["detail"]
    assert len(client.get(f"/api/jobs/{job_id}", headers=admin_headers).json()["release"]["screenshot_urls"]) == 3


def test_keep_only_some_screenshots(client, admin_headers):
    job_id = _job(client, admin_headers)
    ok = client.put(f"/api/jobs/{job_id}/screenshots", headers=admin_headers,
                    json={"urls": ["https://i/old3.png", "https://i/old1.png"]})
    assert ok.status_code == 200
    assert ok.json()["release"]["screenshot_urls"] == ["https://i/old1.png", "https://i/old3.png"]  # order preserved
    bad = client.put(f"/api/jobs/{job_id}/screenshots", headers=admin_headers, json={"urls": ["https://evil/x.png"]})
    assert bad.status_code == 422
