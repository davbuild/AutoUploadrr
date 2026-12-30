from types import SimpleNamespace

import pytest
import qbittorrentapi
from sqlalchemy import select

from app import qbit_import
from app.config import get_settings
from app.db import session_scope
from app.orm import Job, WatchSeen

CONFIG = "config = {'TRACKERS': {'T': {'announce_url': 'https://t.example/a/pk', 'api_key': 'k'}, 'U': {'announce_url': 'https://u.example/a/pk', 'api_key': 'k'}}}"
QBIT = {"host": "qbit.local", "port": 8080, "username": "u", "password": "p", "category": "autouploadrr"}


def torrent(name, *, hash_, path, progress=1.0, tags=""):
    return SimpleNamespace(name=name, hash=hash_, content_path=str(path), progress=progress, tags=tags)


class FakeClient:
    """Stands in for qbittorrentapi.Client; `torrents` is what the category holds, `calls` records how it was asked."""

    torrents: list = []
    calls: list = []
    fail: Exception | None = None

    def __init__(self, **conn):
        FakeClient.calls.append(conn)

    def __enter__(self):
        if FakeClient.fail:
            raise FakeClient.fail
        return self

    def __exit__(self, *exc):
        return False

    def torrents_info(self, **kw):
        FakeClient.calls.append(kw)
        return [t for t in FakeClient.torrents if True]


@pytest.fixture(autouse=True)
def fake_qbit(monkeypatch):
    FakeClient.torrents, FakeClient.calls, FakeClient.fail = [], [], None
    monkeypatch.setattr("app.qbit_import.qbittorrentapi.Client", FakeClient)
    return FakeClient


def _media(name="Some.Movie.2020.1080p.WEB-DL.H.264-GRP.mkv"):
    folder = get_settings().upload_root
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"x" * 10)
    return path


def _setup(client, headers, **extra):
    client.post("/api/settings/import", headers=headers, json={"content": CONFIG})
    client.put("/api/settings/general", headers=headers, json={"qbit": QBIT})
    body = {"qbit_import_category": "import-me", "qbit_import_trackers": ["T"], "qbit_import_enabled": True, **extra}
    out = client.put("/api/settings/general", headers=headers, json=body)
    assert out.status_code == 200, out.text


def _scan(client, headers):
    out = client.post("/api/settings/qbit-import/scan", headers=headers)
    assert out.status_code == 200, out.text
    return out.json()


def _jobs():
    with session_scope() as db:
        return list(db.scalars(select(Job)))


# ---- settings ------------------------------------------------------------------------------------------------------

def test_the_import_is_off_by_default_and_needs_a_complete_setup_to_switch_on(client, admin_headers):
    view = client.get("/api/settings", headers=admin_headers).json()
    assert (view["qbit_import_enabled"], view["qbit_import_category"], view["qbit_import_trackers"]) == (False, "", [])
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})

    def enable(**extra):
        return client.put("/api/settings/general", headers=admin_headers, json={"qbit_import_enabled": True, **extra})

    assert "Configura primero qBittorrent" in enable(qbit_import_category="x", qbit_import_trackers=["T"]).json()["detail"]
    client.put("/api/settings/general", headers=admin_headers, json={"qbit": QBIT})
    assert "categoría" in enable().json()["detail"]
    assert "misma" in enable(qbit_import_category="autouploadrr", qbit_import_trackers=["T"]).json()["detail"]
    assert "trackers" in enable(qbit_import_category="x").json()["detail"]
    assert enable(qbit_import_category="x", qbit_import_trackers=["NOPE"]).status_code == 422
    assert enable(qbit_import_category="x", qbit_import_trackers=["T"]).status_code == 200
    assert client.get("/api/settings", headers=admin_headers).json()["qbit_import_enabled"] is True


def test_default_trackers_are_enough_when_none_are_chosen(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    client.put("/api/settings/general", headers=admin_headers, json={"qbit": QBIT, "default_trackers": ["U"]})
    out = client.put("/api/settings/general", headers=admin_headers, json={"qbit_import_enabled": True, "qbit_import_category": "x"})
    assert out.status_code == 200


# ---- importing -----------------------------------------------------------------------------------------------------

def test_a_finished_torrent_becomes_a_job_that_waits_for_review(client, admin_headers, fake_qbit):
    _setup(client, admin_headers)
    video = _media()
    fake_qbit.torrents = [torrent("Some.Movie", hash_="aaa", path=video)]
    out = _scan(client, admin_headers)
    assert len(out["created"]) == 1 and out["error"] is None
    [job] = _jobs()
    assert job.source == str(video.resolve()) and job.trackers == ["T"]
    assert job.review is True and job.anonymous is False and job.dry_run is False
    assert {"category": "import-me"} in fake_qbit.calls
    assert fake_qbit.calls[0]["host"] == "qbit.local" and fake_qbit.calls[0]["username"] == "u"


def test_the_same_torrent_is_not_imported_twice(client, admin_headers, fake_qbit):
    _setup(client, admin_headers)
    fake_qbit.torrents = [torrent("A", hash_="aaa", path=_media())]
    assert len(_scan(client, admin_headers)["created"]) == 1
    again = _scan(client, admin_headers)
    assert again["created"] == [] and again["known"] == 1
    assert len(_jobs()) == 1


def test_unfinished_torrents_wait(client, admin_headers, fake_qbit):
    _setup(client, admin_headers)
    fake_qbit.torrents = [torrent("A", hash_="aaa", path=_media(), progress=0.42)]
    out = _scan(client, admin_headers)
    assert out["created"] == [] and out["waiting"] == 1
    fake_qbit.torrents[0].progress = 1.0
    assert len(_scan(client, admin_headers)["created"]) == 1


def test_our_own_seeds_are_never_imported_back(client, admin_headers, fake_qbit):
    _setup(client, admin_headers)
    fake_qbit.torrents = [torrent("Ours", hash_="own", path=_media(), tags="T, something")]
    assert _scan(client, admin_headers)["created"] == []
    assert _jobs() == []
    assert _scan(client, admin_headers)["known"] == 1                      # remembered, not re-judged every minute


def test_a_path_outside_the_media_folders_is_reported_not_imported(client, admin_headers, fake_qbit, tmp_path):
    _setup(client, admin_headers)
    outside = tmp_path / "elsewhere.mkv"
    outside.write_bytes(b"x")
    fake_qbit.torrents = [torrent("Far away", hash_="bbb", path=outside), torrent("Missing", hash_="ccc", path="/nope/x.mkv"), torrent("Good", hash_="ddd", path=_media())]
    out = _scan(client, admin_headers)
    assert len(out["created"]) == 1 and len(out["skipped"]) == 2 and out["skipped"][0].startswith("Far away:")
    assert [j.trackers for j in _jobs()] == [["T"]]
    again = _scan(client, admin_headers)                                  # a skipped one is retried: the path map may have been fixed
    assert len(again["skipped"]) == 2 and again["created"] == []


def test_path_translation_fixes_qbittorrents_view_of_the_path(client, admin_headers, fake_qbit):
    _setup(client, admin_headers)
    video = _media("Show.S01E01.1080p.WEB-DL.H.264-GRP.mkv")
    fake_qbit.torrents = [torrent("Show", hash_="eee", path="/downloads/" + video.name)]
    assert _scan(client, admin_headers)["created"] == []
    client.put("/api/settings/general", headers=admin_headers, json={"hook_path_maps": [{"source": "/downloads", "target": str(video.parent)}]})
    assert len(_scan(client, admin_headers)["created"]) == 1


def test_qbittorrent_being_down_is_an_error_message_not_a_crash(client, admin_headers, fake_qbit):
    _setup(client, admin_headers)
    fake_qbit.fail = qbittorrentapi.LoginFailed("bad credentials for p")
    out = _scan(client, admin_headers)
    assert out["error"] == "qBittorrent: LoginFailed" and out["created"] == []
    status = client.get("/api/settings/qbit-import/status", headers=admin_headers).json()
    assert status["error"] == "qBittorrent: LoginFailed" and "bad credentials" not in str(status)


def test_nothing_is_asked_while_the_import_is_off(client, admin_headers, fake_qbit):
    _setup(client, admin_headers, qbit_import_enabled=False)
    fake_qbit.torrents = [torrent("A", hash_="aaa", path=_media())]
    out = _scan(client, admin_headers)
    assert out == {"created": [], "waiting": 0, "known": 0, "skipped": [], "error": None} and fake_qbit.calls == []


def test_forgetting_offers_the_torrents_again_without_touching_the_watched_folder_memory(client, admin_headers, fake_qbit):
    _setup(client, admin_headers)
    fake_qbit.torrents = [torrent("A", hash_="aaa", path=_media())]
    _scan(client, admin_headers)
    with session_scope() as db:
        db.add(WatchSeen(path="/media/inbox/x.mkv", size=1, mtime=1))
    assert client.post("/api/settings/watch/forget", headers=admin_headers).json() == {"forgotten": 1}        # only the folder's entry
    with session_scope() as db:
        assert db.scalar(select(WatchSeen.path).where(WatchSeen.path.like("qbit:%"))) == "qbit:aaa"
    assert client.post("/api/settings/qbit-import/forget", headers=admin_headers).json() == {"forgotten": 1}
    assert len(_scan(client, admin_headers)["created"]) == 1


def test_only_admins_reach_the_import_endpoints(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    user = {"Authorization": f"Bearer {token}"}
    for method, path in (("get", "status"), ("post", "scan"), ("post", "forget")):
        assert getattr(client, method)(f"/api/settings/qbit-import/{path}", headers=user).status_code == 403
        assert getattr(client, method)(f"/api/settings/qbit-import/{path}").status_code == 401


def test_check_config_messages():
    from app.settings_store import AppSettings

    assert qbit_import.check_config(AppSettings()) == "Configura primero qBittorrent"
