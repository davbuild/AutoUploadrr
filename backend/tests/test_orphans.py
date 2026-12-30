import os

import pytest

from app import jobs as jobs_db
from app.config import get_settings
from app.orm import JobStatus
from tests.test_cleanup import _job


def _folder(root, name, files=None):
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    for rel, size in (files or {"video.mkv": 10}).items():
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"x" * size)
    return folder


def _roots():
    s = get_settings()
    return s.upload_root, s.data_dir / "work"


def _list(client, headers):
    return client.get("/api/settings/orphans", headers=headers).json()["items"]


def _me(client, headers):
    return client.get("/api/auth/me", headers=headers).json()["id"]


def test_folders_without_a_job_are_listed_with_their_size(client, admin_headers):
    downloads, work = _roots()
    _folder(downloads, "job-7-1700000000", {"a.mkv": 100, "sub/b.srt": 20})
    _folder(work, "job-7-1700000000", {"shot.png": 5})
    items = _list(client, admin_headers)
    assert {(i["kind"], i["name"], i["size"]) for i in items} == {
        ("media", "job-7-1700000000", 120), ("work", "job-7-1700000000", 5)}
    assert all(i["modified"] for i in items)


def test_folders_that_belong_to_a_job_are_not_leftovers(client, admin_headers):
    me = _me(client, admin_headers)
    job_id = _job(me, JobStatus.DONE, 1)                               # finished jobs keep their files too
    live = _job(me, JobStatus.PROCESSING, 0)
    downloads, _ = _roots()
    for jid in (job_id, live):
        _folder(downloads, jobs_db.job_tag(jobs_db.get_job(jid)))
    assert _list(client, admin_headers) == []


def test_only_job_shaped_folders_count(client, admin_headers):
    downloads, _ = _roots()
    _folder(downloads, "My Movies")                                    # the user's own folder
    _folder(downloads, "job-12")                                       # close, but not a tag
    _folder(downloads, "job-1-2-3")
    (downloads / "job-5-1700000000").write_bytes(b"a file, not a folder")
    assert _list(client, admin_headers) == []


def test_symlinks_are_never_followed_or_listed(client, admin_headers, tmp_path):
    downloads, _ = _roots()
    target = _folder(tmp_path / "elsewhere", "precious")
    downloads.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(target, downloads / "job-9-1700000000", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available here")
    assert _list(client, admin_headers) == []
    out = client.post("/api/settings/orphans/delete", headers=admin_headers,
                      json={"items": [{"kind": "media", "name": "job-9-1700000000"}]}).json()
    assert out["deleted"] == [] and len(out["skipped"]) == 1 and (target / "video.mkv").exists()


def test_deleting_removes_only_what_was_asked(client, admin_headers):
    downloads, work = _roots()
    a = _folder(downloads, "job-1-1700000000")
    b = _folder(downloads, "job-2-1700000000", {"v.mkv": 50})
    w = _folder(work, "job-2-1700000000")
    out = client.post("/api/settings/orphans/delete", headers=admin_headers,
                      json={"items": [{"kind": "media", "name": "job-2-1700000000"}, {"kind": "work", "name": "job-2-1700000000"}]}).json()
    assert out["freed"] == 60                                          # 50 from the download, 10 from the scratch folder
    assert not b.exists() and not w.exists() and a.exists()
    assert {(d["kind"], d["name"]) for d in out["deleted"]} == {("media", "job-2-1700000000"), ("work", "job-2-1700000000")}


def test_a_folder_that_gained_an_owner_since_listing_is_skipped(client, admin_headers):
    me = _me(client, admin_headers)
    job_id = _job(me, JobStatus.DONE, 1)
    tag = jobs_db.job_tag(jobs_db.get_job(job_id))
    downloads, _ = _roots()
    folder = _folder(downloads, tag)
    out = client.post("/api/settings/orphans/delete", headers=admin_headers, json={"items": [{"kind": "media", "name": tag}]}).json()
    assert out["deleted"] == [] and out["skipped"] == [{"kind": "media", "name": tag}] and folder.exists()


@pytest.mark.parametrize("name", ["../data", "..", "job-1-1700000000/../x", "/etc", "C:\\Windows", "job-1-1700000000\\.."])
def test_paths_are_never_accepted_only_tags(client, admin_headers, name):
    downloads, _ = _roots()
    keep = _folder(downloads, "job-3-1700000000")
    out = client.post("/api/settings/orphans/delete", headers=admin_headers, json={"items": [{"kind": "media", "name": name}]}).json()
    assert out["deleted"] == [] and keep.exists()


def test_unknown_kind_and_empty_request_are_rejected(client, admin_headers):
    assert client.post("/api/settings/orphans/delete", headers=admin_headers, json={"items": [{"kind": "data", "name": "job-1-1"}]}).status_code == 422
    assert client.post("/api/settings/orphans/delete", headers=admin_headers, json={"items": []}).status_code == 422


def test_only_admins_reach_it(client, admin_headers):
    assert client.get("/api/settings/orphans").status_code == 401
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    user = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/settings/orphans", headers=user).status_code == 403
    assert client.post("/api/settings/orphans/delete", headers=user, json={"items": [{"kind": "work", "name": "job-1-1"}]}).status_code == 403
