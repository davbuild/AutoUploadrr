from app import jobs
from app.config import get_settings
from app.orm import JobStatus


def _job(client, headers, *, status=JobStatus.FAILED, release=True) -> int:
    me = client.get("/api/auth/me", headers=headers).json()["id"]
    job_id = jobs.new_job(created_by=me, source="/gone/Halo", trackers=["EMU"])
    fields = {"status": status.value, "output_path": "/gone/Halo"}
    if release:
        fields["release"] = {"name": "Halo", "path": "/gone/Halo", "meta": {"kind": "tv", "title": "Halo"}}
    jobs.update_job(job_id, **fields)
    return job_id


def test_a_job_can_be_pointed_at_where_its_files_are_now(client, admin_headers):
    root = get_settings().upload_root
    new = root / "Halo" / "Season 01"
    new.mkdir(parents=True)
    job_id = _job(client, admin_headers)
    assert client.put(f"/api/jobs/{job_id}/path", json={"path": str(new)}).status_code == 401
    resp = client.put(f"/api/jobs/{job_id}/path", json={"path": str(new)}, headers=admin_headers)
    assert resp.status_code == 200, resp.text
    job = jobs.get_job(job_id)
    assert job.output_path == str(new.resolve()) and job.release["path"] == str(new.resolve())
    assert any("Ruta de los archivos cambiada" in e.message for e in jobs.events_after(job_id))


def test_a_path_that_does_not_exist_or_is_outside_the_media_folders_is_refused(client, admin_headers, tmp_path):
    job_id = _job(client, admin_headers)
    missing = client.put(f"/api/jobs/{job_id}/path", json={"path": str(get_settings().upload_root / "nope")}, headers=admin_headers)
    assert missing.status_code == 422
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    assert client.put(f"/api/jobs/{job_id}/path", json={"path": str(outside)}, headers=admin_headers).status_code == 422
    assert jobs.get_job(job_id).output_path == "/gone/Halo"


def test_a_running_job_keeps_its_path(client, admin_headers):
    root = get_settings().upload_root
    root.mkdir(parents=True, exist_ok=True)
    job_id = _job(client, admin_headers, status=JobStatus.UPLOADING)
    assert client.put(f"/api/jobs/{job_id}/path", json={"path": str(root)}, headers=admin_headers).status_code == 409


def test_suggestions_complete_a_typed_path_inside_the_media_folders_only(client, admin_headers):
    root = get_settings().upload_root
    (root / "Halo" / "Season 01").mkdir(parents=True)
    (root / "Halo" / "Season 01" / "Halo.S01E01.mkv").write_bytes(b"x")
    (root / "Hacks").mkdir()
    (root / ".hidden").mkdir()
    assert client.get("/api/jobs/paths").status_code == 401
    listed = client.get("/api/jobs/paths", headers=admin_headers).json()["items"]
    assert [i["path"] for i in listed] == [str(root.resolve())]
    by_prefix = client.get("/api/jobs/paths", params={"q": f"{root}/Ha"}, headers=admin_headers).json()["items"]
    assert sorted(i["path"] for i in by_prefix) == sorted([str((root / "Hacks").resolve()), str((root / "Halo").resolve())])
    inside = client.get("/api/jobs/paths", params={"q": f"{root}/Halo/Season 01/"}, headers=admin_headers).json()["items"]
    assert [(i["path"].endswith("Halo.S01E01.mkv"), i["dir"]) for i in inside] == [(True, False)]
    assert not any(".hidden" in i["path"] for i in client.get("/api/jobs/paths", params={"q": f"{root}/"}, headers=admin_headers).json()["items"])
    assert client.get("/api/jobs/paths", params={"q": "/etc/"}, headers=admin_headers).json()["items"] == []


def test_a_completed_job_can_be_uploaded_again_to_every_tracker(client, admin_headers):
    job_id = _job(client, admin_headers, status=JobStatus.DONE)
    jobs.update_job(job_id, results=[{"tracker": "EMU", "ok": True, "url": "https://t/1"}])
    resp = client.post(f"/api/jobs/{job_id}/retry", json={"again": True}, headers=admin_headers)
    assert resp.status_code == 200, resp.text
    job = jobs.get_job(job_id)
    assert job.results == [] and job.stage == "publish" and job.status != JobStatus.DONE.value
    plain = _job(client, admin_headers, status=JobStatus.DONE)
    assert client.post(f"/api/jobs/{plain}/retry", json={}, headers=admin_headers).status_code == 409           # a plain retry still needs a failure
    assert client.post(f"/api/jobs/{_job(client, admin_headers, status=JobStatus.FAILED)}/retry", json={"again": True}, headers=admin_headers).status_code == 409


def test_a_pack_torrent_holds_only_the_episodes(tmp_path):
    from torf import Torrent

    from app.uploader.mediainfo import list_videos
    from app.uploader.torrent import create_torrent

    pack = tmp_path / "Halo"
    (pack / "Extras").mkdir(parents=True)
    for name in ("Halo.S01E01.mkv", "Halo.S01E02.mkv", "notes.nfo", "Halo.S01E01.en.srt"):
        (pack / name).write_bytes(b"x" * 100)
    (pack / "Extras" / "cover.jpg").write_bytes(b"x")
    path, _ = create_torrent(pack, "https://t/announce", tmp_path / "a.torrent", only=list_videos(pack))
    assert sorted(f.name for f in Torrent.read(path).files) == ["Halo.S01E01.mkv", "Halo.S01E02.mkv"]
    whole, _ = create_torrent(pack, "https://t/announce", tmp_path / "b.torrent")
    assert len(Torrent.read(whole).files) == 5
