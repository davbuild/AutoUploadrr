from pathlib import Path
from unittest.mock import patch

import httpx
import respx

from app.uploader.models import MediaKind, MediaMetadata, Release
from app.uploader.pipeline import UploadPipeline
from app.uploader.qbit import QbitConfig
from app.uploader.trackers.unit3d import Unit3dConfig, Unit3dTracker, payload_preview
from tests.test_review_checks import _review_job


def _cfg(**kw):
    return Unit3dConfig(name="T", base_url="https://t.example", api_key="k", announce_url="https://t.example/a/p", **kw)


def _release(n_shots):
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="M", tmdb_id=1, resolution="1080p", source="WEB-DL")
    return Release(path=Path("/x"), meta=meta, name="M", screenshot_urls=[f"https://i/{i}.png" for i in range(n_shots)])


def test_min_screenshots_rule_is_reported():
    few = payload_preview(_cfg(min_screenshots=3), _release(1), anonymous=False)["problems"]
    assert any("al menos 3" in p and "tiene 1" in p for p in few)
    assert payload_preview(_cfg(min_screenshots=3), _release(3), anonymous=False)["problems"] == []
    assert payload_preview(_cfg(), _release(0), anonymous=False)["problems"] != []  # no rule, but nothing at all


def test_min_screenshots_survives_a_tracker_update(client, admin_headers):
    body = {"base_url": "https://t.example", "api_key": "k", "announce_url": "https://t.example/a/p", "min_screenshots": 3}
    view = client.put("/api/settings/trackers/TT", headers=admin_headers, json=body).json()
    assert next(t for t in view["trackers"] if t["name"] == "TT")["min_screenshots"] == 3
    body.pop("min_screenshots")
    again = client.put("/api/settings/trackers/TT", headers=admin_headers, json=body).json()
    assert next(t for t in again["trackers"] if t["name"] == "TT")["min_screenshots"] == 3  # omitted = keep


@respx.mock
async def test_qbit_gets_a_tag_per_tracker(tmp_path):
    respx.get("https://t.example/api/torrents/filter").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.post("https://t.example/api/torrents/upload").mock(
        return_value=httpx.Response(200, json={"success": True, "data": "https://t.example/t/1"}))
    content = tmp_path / "M.mkv"
    content.write_bytes(b"x" * 20_000)
    release = Release(path=content, meta=MediaMetadata(kind=MediaKind.MOVIE, title="M", tmdb_id=1,
                      resolution="1080p", source="WEB-DL"), name="M")
    pipeline = UploadPipeline(work_dir=tmp_path / "work", qbit=QbitConfig(tags=["aur"], category="c"))
    with patch("app.uploader.pipeline.seed_torrent") as seed:
        results = await pipeline.publish(release, [Unit3dTracker(_cfg())])
    assert results[0].ok
    assert seed.call_args.args[0].tags == ["aur", "T"] and seed.call_args.args[0].category == "c"


def test_torrent_download_requires_a_built_torrent_and_a_job_tracker(client, admin_headers):
    job_id = _review_job(client, admin_headers)
    assert client.get(f"/api/jobs/{job_id}/torrents/FAKE", headers=admin_headers).status_code == 404  # not built yet
    assert client.get(f"/api/jobs/{job_id}/torrents/OTHER", headers=admin_headers).status_code == 404  # not in the job

    from app import jobs as jobs_db
    from app.config import get_settings
    folder = get_settings().data_dir / "work" / jobs_db.job_tag(jobs_db.get_job(job_id)) / "torrents"
    folder.mkdir(parents=True)
    (folder / "Movie.2020.FAKE.torrent").write_bytes(b"d4:infod4:name1:xee")
    ok = client.get(f"/api/jobs/{job_id}/torrents/FAKE", headers=admin_headers)
    assert ok.status_code == 200 and ok.headers["content-type"] == "application/x-bittorrent"
    assert ok.content.startswith(b"d4:info")


def test_torrent_download_needs_auth_and_blocks_path_tricks(client, admin_headers):
    job_id = _review_job(client, admin_headers)
    assert client.get(f"/api/jobs/{job_id}/torrents/FAKE").status_code == 401
    assert client.get(f"/api/jobs/{job_id}/torrents/..%2F..%2Fapp.db", headers=admin_headers).status_code == 404
