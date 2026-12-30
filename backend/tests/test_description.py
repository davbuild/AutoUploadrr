from pathlib import Path

from app.db import session_scope
from app.orm import Job, JobStatus
from app.uploader.description import base_description, default_description, final_description
from app.uploader.models import MediaKind, MediaMetadata, Release
from tests.test_api import CONFIG_TEXT


def _release(**kw) -> Release:
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="Movie", year=2020, overview="A film about things.")
    return Release(path=Path("/x"), meta=meta, name="Movie.2020", **kw)


def test_default_has_synopsis_then_linked_screenshots():
    text = default_description(_release(screenshot_urls=["https://i/1.png", "https://i/2.png"]))
    assert text.startswith("A film about things.")
    assert "[url=https://i/1.png][img=350]https://i/1.png[/img][/url]" in text
    assert text.count("[center]") == 1 and text.endswith("[/center]")


def test_default_without_extras_is_empty():
    release = Release(path=Path("/x"), meta=MediaMetadata(kind=MediaKind.MOVIE, title="M"), name="M")
    assert default_description(release) == ""


def test_user_text_replaces_generated_base_but_signature_still_appended():
    release = _release(description="My own text")
    assert base_description(release) == "My own text"
    assert final_description(release, "[center]seed[/center]") == "My own text\n\n[center]seed[/center]"


def test_empty_override_is_respected_not_regenerated():
    release = _release(description="")
    assert base_description(release) == ""
    assert final_description(release, "SIG") == "SIG"


def _awaiting_review_job(client, admin_headers, anonymous=False) -> int:
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG_TEXT})
    me = client.get("/api/auth/me", headers=admin_headers).json()
    release = _release(screenshot_urls=["https://i/1.png"]).model_dump(mode="json")
    with session_scope() as db:
        job = Job(
            created_by=me["id"], source="/data/x.mkv", trackers=["FAKE"],
            status=JobStatus.AWAITING_REVIEW.value, stage="publish", release=release, anonymous=anonymous,
        )
        db.add(job)
        db.flush()
        return job.id


def test_preview_renders_tracker_signature_and_draft(client, admin_headers):
    job_id = _awaiting_review_job(client, admin_headers)
    r = client.post(f"/api/jobs/{job_id}/preview", headers=admin_headers, json={})
    assert r.status_code == 200
    body = r.json()
    assert body["trackers"][0]["name"] == "FAKE"
    assert body["trackers"][0]["bbcode"].endswith("[center]seed[/center]")  # FAKE's signature from the config
    assert body["trackers"][0]["signature"] == "[center]seed[/center]"
    # the client rebuilds the final text as base + blank line + signature; it must match the server
    joined = "\n\n".join(p for p in (body["base"].strip(), body["trackers"][0]["signature"].strip()) if p)
    assert joined == body["trackers"][0]["bbcode"]
    assert body["base"] == body["generated"]

    draft = client.post(
        f"/api/jobs/{job_id}/preview", headers=admin_headers, json={"description": "Draft text", "name": "New.Name"}
    ).json()
    assert draft["name"] == "New.Name" and draft["trackers"][0]["bbcode"].startswith("Draft text")
    # previewing must not modify the job
    stored = client.get(f"/api/jobs/{job_id}", headers=admin_headers).json()
    assert stored["release"]["name"] == "Movie.2020" and stored["release"]["description"] is None


def test_preview_uses_anon_signature_for_anonymous_jobs(client, admin_headers):
    job_id = _awaiting_review_job(client, admin_headers, anonymous=True)
    bbcode = client.post(f"/api/jobs/{job_id}/preview", headers=admin_headers, json={}).json()["trackers"][0]["bbcode"]
    assert "[center]seed[/center]" not in bbcode  # FAKE defines no anon_signature


def test_approve_saves_description_and_rejects_oversize(client, admin_headers):
    job_id = _awaiting_review_job(client, admin_headers)
    too_big = client.post(f"/api/jobs/{job_id}/approve", headers=admin_headers, json={"description": "x" * 20_001})
    assert too_big.status_code == 422
    ok = client.post(f"/api/jobs/{job_id}/approve", headers=admin_headers, json={"description": "Edited"})
    assert ok.status_code == 200 and ok.json()["release"]["description"] == "Edited"


def test_preview_requires_a_prepared_release(client, admin_headers):
    me = client.get("/api/auth/me", headers=admin_headers).json()
    with session_scope() as db:
        job = Job(created_by=me["id"], source="/data/x.mkv", trackers=["FAKE"])
        db.add(job)
        db.flush()
        job_id = job.id
    assert client.post(f"/api/jobs/{job_id}/preview", headers=admin_headers, json={}).status_code == 409
