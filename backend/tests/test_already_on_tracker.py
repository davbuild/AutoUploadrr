import asyncio
from types import SimpleNamespace

import httpx
import respx

from app import jobs
from app.config import get_settings
from app.orm import JobStatus
from app.runner import JobRunner
from app.settings_store import load_settings

CONFIG = """
config = {'TRACKERS': {
  'ONE': {'announce_url': 'https://one.example/announce/pk1', 'api_key': 'key-one'},
  'TWO': {'announce_url': 'https://two.example/announce/pk2', 'api_key': 'key-two'},
}}
"""


def _release(kind="movie", **meta) -> dict:
    return {"path": "/media/x.mkv", "name": "X", "meta": {"kind": kind, "title": "X", "tmdb_id": 603, **meta}}


def _job(release, trackers=("ONE", "TWO"), **extra):
    return SimpleNamespace(release=release, trackers=list(trackers), results=[], force_upload=False, series_mode="auto", **extra)


def _ask(job) -> list[str]:
    return list(asyncio.run(JobRunner._already_there(None, job, load_settings())))


def _filter(host, data):
    return respx.get(f"https://{host}.example/api/torrents/filter").mock(return_value=httpx.Response(200, json={"data": data}))


@respx.mock
def test_a_movie_already_on_a_tracker_is_found(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    _filter("one", [{"attributes": {"name": "X 1080p", "size": 1}}])
    _filter("two", [])
    assert _ask(_job(_release())) == ["ONE"]


@respx.mock
def test_the_link_is_the_title_page_not_the_torrent(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    _filter("one", [{"attributes": {"name": "X 1080p", "size": 1, "details_link": "https://one.example/torrents/238"}}])
    _filter("two", [])
    assert asyncio.run(JobRunner._already_there(None, _job(_release()), load_settings())) == {"ONE": "https://one.example/torrents/similar/1.603"}


@respx.mock
def test_a_season_pack_only_matches_the_whole_season_not_an_episode(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    _filter("one", [{"attributes": {"name": "X S01E03", "season_number": 1, "episode_number": 3}}])
    _filter("two", [{"attributes": {"name": "X S01", "season_number": 1, "episode_number": 0}}])
    assert _ask(_job(_release("tv", season=1))) == ["TWO"]
    assert _ask(_job(_release("tv", season=1, episode=3, episodes=[3]))) == ["ONE"]


@respx.mock
def test_nothing_is_skipped_when_forced_unmatched_or_the_tracker_fails(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    _filter("one", [{"attributes": {"name": "X"}}])
    respx.get("https://two.example/api/torrents/filter").mock(return_value=httpx.Response(500))
    job = _job(_release())
    assert _ask(job) == ["ONE"]
    job.force_upload = True
    assert _ask(job) == []
    assert _ask(_job(_release(tmdb_id=None))) == []
    assert _ask(_job(_release("tv", complete_series=True))) == []        # no season: not a plain match


def test_retrying_a_job_that_was_already_there_uploads_anyway(client, admin_headers):
    client.post("/api/queue/pause", headers=admin_headers)
    path = get_settings().upload_root / "known.mkv"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * 2048)
    job_id = jobs.new_job(created_by=1, source=str(path), trackers=["ONE"])
    jobs.update_job(job_id, status=JobStatus.ALREADY_ON_TRACKER.value, stage="publish", release=_release())
    assert JobStatus.ALREADY_ON_TRACKER.finished
    retried = client.post(f"/api/jobs/{job_id}/retry", headers=admin_headers)
    assert retried.status_code == 200 and retried.json()["status"] == "queued"
    assert jobs.get_job(job_id).force_upload is True
