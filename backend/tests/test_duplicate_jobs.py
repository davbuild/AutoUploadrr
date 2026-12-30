from app import jobs
from app.config import get_settings
from app.orm import JobStatus

CONFIG = "config = {'TRACKERS': {'T': {'announce_url': 'https://t.example/a/pk', 'api_key': 'k'}}}"


def _job(source="/media/x.mkv", status=JobStatus.DONE, **fields) -> int:
    job_id = jobs.new_job(created_by=1, source=source, trackers=["T"], **fields)
    jobs.update_job(job_id, status=status.value)
    return job_id


def test_lists_groups_with_the_oldest_first_and_ignores_failed(client, admin_headers):
    client.post("/api/queue/pause", headers=admin_headers)
    a, b = _job("/media/dup-a.mkv"), _job("/media/dup-a.mkv", JobStatus.AWAITING_REVIEW)
    _job("/media/dup-a.mkv", JobStatus.FAILED)
    _job("/media/alone.mkv")
    groups = [g for g in client.get("/api/jobs/duplicates", headers=admin_headers).json() if g["source"] == "/media/dup-a.mkv"]
    assert len(groups) == 1 and [j["id"] for j in groups[0]["jobs"]] == [a, b]


def test_creating_a_second_job_for_the_same_source_asks_first(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    client.post("/api/queue/pause", headers=admin_headers)
    path = get_settings().upload_root / "dup-create.mkv"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * 2048)
    body = {"source": str(path), "trackers": ["T"], "dry_run": True}
    first = client.post("/api/jobs", headers=admin_headers, json=body)
    assert first.status_code == 201
    again = client.post("/api/jobs", headers=admin_headers, json=body)
    assert again.status_code == 409 and "Ya existe" in again.json()["detail"]
    forced = client.post("/api/jobs", headers=admin_headers, json={**body, "allow_duplicate": True})
    assert forced.status_code == 201
