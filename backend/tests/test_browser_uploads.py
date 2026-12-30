import os
import time

import pytest

from app.config import get_settings
from app.uploadfiles import FOLDER, clean_name, free_name, sweep_stale_parts

CONFIG = "config = {'TRACKERS': {'T': {'announce_url': 'https://t.example/a/pk', 'api_key': 'k'}}}"


def _put(client, headers, name, content=b"x" * 2048, **kw):
    return client.put("/api/uploads", headers=headers, params={"name": name}, content=content, **kw)


def _folder():
    return get_settings().upload_root / FOLDER


# ---- names -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    ("Movie.2020.1080p.mkv", "Movie.2020.1080p.mkv"),
    ("C:\\Users\\me\\Videos\\Show.S01E01.MP4", "Show.S01E01.MP4"),
    ("../../etc/Movie.mkv", "Movie.mkv"),
    ("a/b/c/d.mkv", "d.mkv"),
    ('We<ird>:"na|me?*.mkv', "We_ird___na_me__.mkv"),
    ("  spaced name .mkv", "spaced name .mkv"),
    ("tab\tand\nnewline.mkv", "tab_and_newline.mkv"),
])
def test_names_stay_in_their_folder(raw, expected):
    assert clean_name(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "...", ".mkv", "/", "movie.exe", "movie.mkv.sh", "notes.txt", "no-extension", "archive.rar"])
def test_only_video_names_are_accepted(raw):
    with pytest.raises(ValueError):
        clean_name(raw)


def test_a_very_long_name_is_cut_but_keeps_its_extension():
    name = clean_name("x" * 400 + ".mkv")
    assert len(name) <= 180 and name.endswith(".mkv")


def test_an_upload_never_overwrites(tmp_path):
    (tmp_path / "a.mkv").write_bytes(b"1")
    assert free_name(tmp_path, "a.mkv").name == "a-1.mkv"
    (tmp_path / "a-1.mkv").write_bytes(b"1")
    (tmp_path / "a-2.mkv.part").write_bytes(b"1")
    assert free_name(tmp_path, "a.mkv").name == "a-3.mkv"
    assert free_name(tmp_path, "b.mkv").name == "b.mkv"


# ---- the endpoint --------------------------------------------------------------------------------------------------------

def test_a_file_arrives_whole_and_becomes_a_usable_path(client, admin_headers):
    data = os.urandom(300_000)
    out = _put(client, admin_headers, "Some.Movie.2020.1080p.WEB-DL-GRP.mkv", data)
    assert out.status_code == 200
    body = out.json()
    assert body["size"] == len(data) and body["name"] == "Some.Movie.2020.1080p.WEB-DL-GRP.mkv"
    saved = _folder() / body["name"]
    assert saved.read_bytes() == data and body["path"] == str(saved)
    assert not list(_folder().glob("*.part"))
    # the returned path is accepted as a job source
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    client.post("/api/queue/pause", headers=admin_headers)
    job = client.post("/api/jobs", headers=admin_headers, json={"source": body["path"], "trackers": ["T"], "dry_run": True})
    assert job.status_code == 201, job.text


def test_the_same_name_twice_keeps_both(client, admin_headers):
    first = _put(client, admin_headers, "a.mkv", b"one").json()
    second = _put(client, admin_headers, "a.mkv", b"two").json()
    assert (first["name"], second["name"]) == ("a.mkv", "a-1.mkv")
    assert (_folder() / "a.mkv").read_bytes() == b"one" and (_folder() / "a-1.mkv").read_bytes() == b"two"


def test_a_path_in_the_name_cannot_escape(client, admin_headers):
    out = _put(client, admin_headers, "../../../../tmp/evil.mkv", b"x")
    assert out.status_code == 200 and out.json()["name"] == "evil.mkv"
    assert os.path.dirname(out.json()["path"]) == str(_folder())


@pytest.mark.parametrize("name", ["movie.exe", "notes.txt", "...", "x.mkv.sh"])
def test_non_videos_are_refused_before_anything_is_written(client, admin_headers, name):
    out = _put(client, admin_headers, name)
    assert out.status_code == 422
    assert not _folder().exists() or not list(_folder().iterdir())


def test_an_empty_file_is_refused_and_leaves_nothing(client, admin_headers):
    out = _put(client, admin_headers, "empty.mkv", b"")
    assert out.status_code == 422 and out.json()["detail"] == "El archivo está vacío"
    assert not list(_folder().iterdir())


def test_the_size_limit(client, admin_headers, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_gb", 1e-6)               # ~1 KB
    declared = _put(client, admin_headers, "big.mkv", b"x" * 5000)
    assert declared.status_code == 413 and "máximo" in declared.json()["detail"]
    streamed = client.put("/api/uploads", headers=admin_headers, params={"name": "big2.mkv"}, content=iter([b"x" * 600, b"x" * 600]))
    assert streamed.status_code == 413                                       # no Content-Length: caught while streaming
    assert not list(_folder().iterdir())                                     # and no half file is left behind


def test_not_enough_free_space(client, admin_headers, monkeypatch):
    monkeypatch.setattr("app.api.uploads.disk_usage", lambda path: type("U", (), {"free": 1000})())
    out = _put(client, admin_headers, "a.mkv", b"x" * 5000)
    assert out.status_code == 507 and "espacio" in out.json()["detail"]
    streamed = client.put("/api/uploads", headers=admin_headers, params={"name": "b.mkv"}, content=iter([b"x" * 600, b"x" * 600]))
    assert streamed.status_code == 507 and not list(_folder().iterdir())


def test_the_minimum_free_space_setting_is_respected(client, admin_headers, monkeypatch):
    monkeypatch.setattr("app.api.uploads.disk_usage", lambda path: type("U", (), {"free": 5 * 1024**3})())
    client.put("/api/settings/general", headers=admin_headers, json={"min_free_gb": 5})
    assert _put(client, admin_headers, "a.mkv", b"x").status_code == 507       # all the free space is reserved


def test_a_dropped_connection_leaves_no_partial_file(client, admin_headers):
    def broken():
        yield b"x" * 4096
        raise ConnectionError("client went away")

    with pytest.raises(ConnectionError):
        client.put("/api/uploads", headers=admin_headers, params={"name": "cut.mkv"}, content=broken())
    assert not list(_folder().iterdir())


def test_access_and_audit(client, admin_headers):
    assert client.put("/api/uploads", params={"name": "a.mkv"}, content=b"x").status_code == 401
    token = client.post("/api/tokens", headers=admin_headers, json={"name": "x"}).json()["token"]
    assert client.put("/api/uploads", headers={"Authorization": f"Bearer {token}"}, params={"name": "a.mkv"}, content=b"x").status_code == 403
    _put(client, admin_headers, "a.mkv", b"hello")
    row = next(r for r in client.get("/api/audit", headers=admin_headers).json() if r["action"] == "file.upload")
    assert row["target"] == "a.mkv" and row["detail"] == "5 bytes"
    assert client.put("/api/uploads", headers=admin_headers, content=b"x").status_code == 422        # no name at all


def test_a_misplaced_uploads_folder_is_refused(client, admin_headers, monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "media_roots", [tmp_path / "elsewhere"])
    (tmp_path / "elsewhere").mkdir()
    out = _put(client, admin_headers, "a.mkv")
    assert out.status_code == 409 and "carpetas de medios permitidas" in out.json()["detail"]


def test_old_half_written_uploads_are_swept_but_new_ones_and_finished_files_stay(tmp_path):
    old, new, done = tmp_path / "old.mkv.part", tmp_path / "new.mkv.part", tmp_path / "done.mkv"
    for f in (old, new, done):
        f.write_bytes(b"x")
    long_ago = time.time() - 3 * 24 * 3600
    os.utime(old, (long_ago, long_ago))
    os.utime(done, (long_ago, long_ago))
    assert sweep_stale_parts(tmp_path) == 1
    assert not old.exists() and new.exists() and done.exists()
    assert sweep_stale_parts(tmp_path / "missing") == 0
