import asyncio
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app import jobs as jobs_db
from app.config import get_settings
from app.db import session_scope
from app.guards import InvalidSource
from app.orm import Job, WatchSeen
from app.runner import JobRunner
from app.settings_store import AppSettings
from app.uploader.trackers.unit3d import Unit3dConfig
from app.watcher import SETTLE_SECONDS, Watcher, prepare_folder

NOW = 1_800_000_000.0   # a fixed "current time" so ages are exact
OLD = NOW - 3600        # modified an hour ago: finished copying


def _tracker(name="T") -> Unit3dConfig:
    return Unit3dConfig(name=name, base_url=f"https://{name.lower()}.example", api_key="k", announce_url="https://x/a/p")


@pytest.fixture
def inbox(client):
    folder = get_settings().data_dir / "media" / "inbox"
    folder.mkdir(parents=True)
    return folder


def _cfg(folder: Path, **kw) -> AppSettings:
    base = dict(watch_enabled=True, watch_dir=str(folder), watch_trackers=["T"], trackers=[_tracker()])
    return AppSettings(**{**base, **kw})


def _video(path: Path, size=100, mtime=OLD) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"v" * size)
    os.utime(path, (mtime, mtime))
    return path


def _scan(watcher: Watcher, cfg: AppSettings, now=NOW):
    return watcher.scan(cfg, get_settings().allowed_roots, now=now)


def _job(job_id: int) -> Job:
    return jobs_db.get_job(job_id)


def _seen() -> int:
    with session_scope() as db:
        return db.scalar(select(func.count()).select_from(WatchSeen))


# ---- what becomes a job ----------------------------------------------------------------------------

def test_a_finished_file_becomes_a_job_that_waits_for_review(inbox):
    video = _video(inbox / "Movie.2020.1080p.WEB-DL.H.264-GRP.mkv")
    result = _scan(Watcher(), _cfg(inbox, watch_anonymous=True, watch_dry_run=True))
    assert len(result.created) == 1 and result.error is None
    job = _job(result.created[0])
    assert (job.source, job.trackers) == (str(video), ["T"])
    assert job.review is True, "the watcher must never skip the review step"
    assert (job.anonymous, job.dry_run) == (True, True) and job.stage == "prepare"
    events = [e.message for e in jobs_db.events_after(job.id)]
    assert any("Detectado en la carpeta vigilada: Movie.2020" in m for m in events)
    assert _seen() == 1


def test_review_stays_on_even_if_everything_else_is_off(inbox):
    _video(inbox / "a.mkv")
    job = _job(_scan(Watcher(), _cfg(inbox, watch_anonymous=False, watch_dry_run=False)).created[0])
    assert job.review is True and job.dry_run is False


def test_a_folder_with_videos_is_one_job(inbox):
    _video(inbox / "Show.Name.S01" / "Show.Name.S01E01.mkv")
    _video(inbox / "Show.Name.S01" / "Show.Name.S01E02.mkv")
    result = _scan(Watcher(), _cfg(inbox))
    assert len(result.created) == 1 and _job(result.created[0]).source == str(inbox / "Show.Name.S01")


def test_several_entries_become_several_jobs(inbox):
    for name in ("a.mkv", "b.mp4", "c.avi"):
        _video(inbox / name)
    assert len(_scan(Watcher(), _cfg(inbox)).created) == 3


# ---- when it waits -------------------------------------------------------------------------------------

def test_a_recently_touched_file_waits_until_it_is_old_enough(inbox):
    watcher = Watcher()
    _video(inbox / "copying.mkv", mtime=int(NOW) - (SETTLE_SECONDS - 5))
    first = _scan(watcher, _cfg(inbox))
    assert first.created == [] and first.waiting == 1
    later = _scan(watcher, _cfg(inbox), now=NOW + 30)                 # now older than the settle time
    assert len(later.created) == 1 and later.waiting == 0


def test_a_file_that_changed_size_since_the_last_scan_waits_even_if_its_date_looks_old(inbox):
    watcher = Watcher()
    cfg = _cfg(inbox)
    video = _video(inbox / "growing.mkv", size=100, mtime=int(NOW) - 5)     # touched 5 s ago: seen, size remembered
    assert _scan(watcher, cfg).waiting == 1
    video.write_bytes(b"v" * 500)
    os.utime(video, (OLD, OLD))                                        # a copy that keeps an old timestamp
    grown = _scan(watcher, cfg)
    assert grown.created == [] and grown.waiting == 1                  # 100 -> 500 bytes since last round: wait
    assert len(_scan(watcher, cfg).created) == 1                       # unchanged on the following round


def test_partial_hidden_system_and_non_video_entries_are_ignored(inbox):
    for name in ("movie.mkv.part", "movie.mkv.!qB", ".hidden.mkv", "notes.nfo", "cover.jpg", "~lock.mkv", "movie.mkv.crdownload"):
        _video(inbox / name)
    _video(inbox / "@eaDir" / "thumb.mkv")
    (inbox / "empty-folder").mkdir()
    _video(inbox / "only-text" / "readme.txt")
    result = _scan(Watcher(), _cfg(inbox))
    assert result.created == [] and result.waiting == 0 and result.known == 0


def test_symbolic_links_are_never_followed(inbox, tmp_path):
    outside = _video(tmp_path / "outside" / "secret.mkv")
    try:
        (inbox / "link.mkv").symlink_to(outside)
        (inbox / "linked-folder").symlink_to(outside.parent, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this system does not allow creating symbolic links")
    assert _scan(Watcher(), _cfg(inbox)).created == []


# ---- remembering -------------------------------------------------------------------------------------

def test_the_same_file_is_not_queued_twice_but_a_changed_one_is(inbox):
    watcher = Watcher()
    video = _video(inbox / "a.mkv", size=100)
    assert len(_scan(watcher, _cfg(inbox)).created) == 1
    again = _scan(watcher, _cfg(inbox))
    assert again.created == [] and again.known == 1

    _video(inbox / "a.mkv", size=250)                                   # replaced by a different file
    assert _scan(watcher, _cfg(inbox)).created == []                    # its size changed since last round: wait once
    assert len(_scan(watcher, _cfg(inbox)).created) == 1 and _seen() == 1     # then queued; same row, updated

    video.unlink()
    assert _scan(watcher, _cfg(inbox)).created == []


def test_deleting_the_job_does_not_bring_the_file_back_but_forgetting_does(inbox):
    watcher = Watcher()
    _video(inbox / "a.mkv")
    job_id = _scan(watcher, _cfg(inbox)).created[0]
    with session_scope() as db:
        db.delete(db.get(Job, job_id))
    assert _scan(watcher, _cfg(inbox)).created == []          # still remembered
    assert watcher.forget() == 1
    assert len(_scan(watcher, _cfg(inbox)).created) == 1


# ---- configuration problems ---------------------------------------------------------------------------

def test_disabled_does_nothing_and_says_so(inbox):
    _video(inbox / "a.mkv")
    watcher = Watcher()
    assert _scan(watcher, _cfg(inbox, watch_enabled=False)).created == []
    assert watcher.status["watching"] is False


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"watch_dir": ""}, "Indica la carpeta vigilada"),
        ({"watch_dir": "/definitely/not/here"}, "carpetas de medios"),
        ({"watch_trackers": [], "default_trackers": []}, "Elige los trackers"),
        ({"watch_trackers": ["GHOST"]}, "Elige los trackers"),
    ],
)
def test_a_bad_configuration_is_reported_not_raised(inbox, overrides, message):
    _video(inbox / "a.mkv")
    watcher = Watcher()
    result = _scan(watcher, _cfg(inbox, **overrides))
    assert result.created == [] and message in (result.error or "")
    assert message in watcher.status["error"]


def test_default_trackers_are_used_when_none_are_chosen_for_the_folder(inbox):
    _video(inbox / "a.mkv")
    result = _scan(Watcher(), _cfg(inbox, watch_trackers=[], default_trackers=["T"]))
    assert _job(result.created[0]).trackers == ["T"]


def test_the_folder_must_be_inside_the_media_directories(inbox, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    _video(outside / "a.mkv")
    assert "carpetas de medios" in (_scan(Watcher(), _cfg(outside)).error or "")


def test_prepare_folder_creates_only_the_last_level_and_refuses_escapes(client):
    roots = get_settings().allowed_roots
    base = get_settings().data_dir / "media"
    base.mkdir(parents=True, exist_ok=True)
    made = prepare_folder(str(base / "new-inbox"), roots)
    assert Path(made).is_dir() and Path(made).name == "new-inbox"
    with pytest.raises(InvalidSource):
        prepare_folder(str(base / "a" / "b" / "c"), roots)          # two missing levels: not created
    with pytest.raises(InvalidSource):
        prepare_folder(str(base / ".." / ".." / "escape"), roots)   # parent resolves outside the roots
    with pytest.raises(InvalidSource):
        prepare_folder("/", roots)


# ---- the loop and the API -------------------------------------------------------------------------------

async def test_the_loop_scans_once_per_round_and_survives_a_failure(client, monkeypatch):
    runner = JobRunner(get_settings())
    calls = []

    async def counting_scan():
        calls.append(1)
        raise RuntimeError("disk on fire")

    async def stop(_seconds):
        raise asyncio.CancelledError

    monkeypatch.setattr(runner, "scan_watched_folder", counting_scan)
    monkeypatch.setattr("app.runner.asyncio.sleep", stop)
    with pytest.raises(asyncio.CancelledError):
        await runner._watch_loop()          # the error is logged; the loop reaches its sleep
    assert calls == [1]


def _save_watch(client, headers, folder: Path, **kw):
    client.post("/api/settings/import", headers=headers, json={"content":
                "config = {'TRACKERS': {'T': {'announce_url': 'https://t.example/announce/pk', 'api_key': 'key'}}}"})
    body = {"watch_enabled": True, "watch_dir": str(folder), "watch_trackers": ["T"], "watch_dry_run": True, **kw}
    return client.put("/api/settings/general", headers=headers, json=body)


def test_saving_the_watch_settings_validates_them(client, admin_headers, inbox, tmp_path):
    ok = _save_watch(client, admin_headers, inbox).json()
    assert ok["watch_enabled"] and ok["watch_dir"] == str(inbox) and ok["watch_trackers"] == ["T"]

    made = client.put("/api/settings/general", headers=admin_headers, json={"watch_dir": str(inbox.parent / "fresh")}).json()
    assert Path(made["watch_dir"]).is_dir()                                                     # last level created

    for bad in ({"watch_dir": str(tmp_path)}, {"watch_dir": "/etc"}, {"watch_trackers": ["GHOST"]},
                {"watch_dir": ""}, {"watch_trackers": []}):
        r = client.put("/api/settings/general", headers=admin_headers, json={**bad})
        assert r.status_code == 422, bad
    # enabling needs both a folder and a tracker, and a refused save changes nothing
    client.put("/api/settings/general", headers=admin_headers, json={"watch_enabled": False, "watch_dir": "", "watch_trackers": []})
    assert client.put("/api/settings/general", headers=admin_headers, json={"watch_enabled": True}).status_code == 422
    assert client.get("/api/settings", headers=admin_headers).json()["watch_enabled"] is False


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg needed for the sample video")
def test_scanning_from_the_api_queues_a_job_that_reaches_the_review_step(client, admin_headers, inbox):
    video = inbox / "Some.Movie.2020.1080p.WEB-DL.H.264-GRP.mkv"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=10", str(video)],
                   check=True, capture_output=True)
    os.utime(video, (time.time() - 3600, time.time() - 3600))
    _save_watch(client, admin_headers, inbox)

    scan = client.post("/api/settings/watch/scan", headers=admin_headers).json()
    assert len(scan["created"]) == 1 and scan["error"] is None
    job_id = scan["created"][0]
    state = {}
    for _ in range(80):
        state = client.get(f"/api/jobs/{job_id}", headers=admin_headers).json()
        if state["status"] in {"awaiting_review", "failed", "done"}:
            break
        time.sleep(0.5)
    assert state["status"] == "awaiting_review", state["error"]
    assert state["dry_run"] is True and state["review"] is True

    assert client.post("/api/settings/watch/scan", headers=admin_headers).json()["created"] == []   # nothing new
    status = client.get("/api/settings/watch/status", headers=admin_headers).json()
    assert status["watching"] is True and status["created_total"] >= 1 and status["error"] is None
    assert client.post("/api/settings/watch/forget", headers=admin_headers).json() == {"forgotten": 1}


def test_watch_endpoints_are_admin_only(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    user = {"Authorization": f"Bearer {token}"}
    for method, path in (("get", "/api/settings/watch/status"), ("post", "/api/settings/watch/scan"), ("post", "/api/settings/watch/forget")):
        assert getattr(client, method)(path, headers=user).status_code == 403, path
        assert getattr(client, method)(path).status_code == 401, path


def test_games_become_jobs_like_videos(inbox):
    rom = inbox / "Super Mario World (USA).sfc"
    rom.write_bytes(b"x")
    os.utime(rom, (OLD, OLD))
    (inbox / "notes.txt").write_text("not a game")
    os.utime(inbox / "notes.txt", (OLD, OLD))
    result = _scan(Watcher(), _cfg(inbox))
    assert len(result.created) == 1
