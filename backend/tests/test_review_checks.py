from pathlib import Path

import httpx
import respx

from app.db import session_scope
from app.orm import Job, JobStatus
from app.uploader.models import MediaKind, MediaMetadata, Release
from app.uploader.trackers.unit3d import Unit3dConfig, payload_preview, resolve_ids
from tests.test_api import CONFIG_TEXT

CFG = Unit3dConfig(name="T", base_url="https://t.example", api_key="k", announce_url="https://t.example/a/p")


def _meta(**kw):
    base = dict(kind=MediaKind.MOVIE, title="Movie", year=2020, tmdb_id=7, resolution="1080p", source="WEB-DL")
    return MediaMetadata(**{**base, **kw})


def test_resolve_ids_reports_every_missing_field_without_raising():
    ids, missing = resolve_ids(CFG, _meta(source=None, resolution="8K"))
    assert ids == {"category_id": 1}
    assert missing == [("type_id", ""), ("resolution_id", "8K")]


def test_payload_preview_explains_the_form_and_flags_problems():
    release = Release(path=Path("/x"), meta=_meta(source="Encode"), name="Movie.2020", screenshot_urls=["https://i/1.png"])
    out = payload_preview(CFG, release, anonymous=True)
    rows = {f["label"]: f for f in out["fields"]}
    assert rows["Tipo"]["sent"] == "type_id = 3" and rows["Resolución"]["sent"] == "resolution_id = 3"
    assert rows["Anónimo"]["value"] == "sí" and out["problems"] == []

    bad = Release(path=Path("/x"), meta=_meta(source=None, tmdb_id=None), name="M")
    problems = payload_preview(CFG, bad, anonymous=False)["problems"]
    assert any("para tipo" in p for p in problems) and any("TMDb" in p for p in problems)


def _review_job(client, admin_headers, **meta_kw) -> int:
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG_TEXT})
    me = client.get("/api/auth/me", headers=admin_headers).json()
    release = Release(path=Path("/x"), meta=_meta(**meta_kw), name="Movie.2020.1080p.WEB-DL", screenshot_urls=["https://i/1.png"])
    with session_scope() as db:
        job = Job(created_by=me["id"], source="/data/x.mkv", trackers=["FAKE"],
                  status=JobStatus.AWAITING_REVIEW.value, stage="publish", release=release.model_dump(mode="json"))
        db.add(job)
        db.flush()
        return job.id


def test_payload_endpoint_lists_fixable_options(client, admin_headers):
    job_id = _review_job(client, admin_headers, source=None)
    body = client.post(f"/api/jobs/{job_id}/payload", headers=admin_headers, json={}).json()
    assert body["trackers"][0]["problems"], "missing source must be reported before uploading"
    options = body["options"]
    assert {"Full Disc", "Remux", "Encode", "WEB-DL"} <= set(options["types"])
    assert "BluRay" in options["sources"] and "1080p" in options["resolutions"]


def test_set_meta_fixes_the_source_and_the_type_and_rebuilds_the_name(client, admin_headers):
    job_id = _review_job(client, admin_headers, source=None)
    resp = client.put(f"/api/jobs/{job_id}/meta", headers=admin_headers, json={"source": "BluRay"})
    assert resp.status_code == 200
    release = resp.json()["release"]
    assert release["meta"]["source"] == "BluRay" and "BluRay" in release["name"]
    # a BluRay could be an encode, a remux or a disc, so the source alone does not settle the tracker type
    unsettled = client.post(f"/api/jobs/{job_id}/payload", headers=admin_headers, json={}).json()
    assert any("para tipo" in p for p in unsettled["trackers"][0]["problems"])

    typed = client.put(f"/api/jobs/{job_id}/meta", headers=admin_headers, json={"release_type": "Remux"}).json()
    assert typed["release"]["meta"]["release_type"] == "Remux" and "REMUX" in typed["release"]["name"]
    after = client.post(f"/api/jobs/{job_id}/payload", headers=admin_headers, json={}).json()
    assert not any("para tipo" in p for p in after["trackers"][0]["problems"])
    sent = {f["label"]: f["sent"] for f in after["trackers"][0]["fields"]}
    assert sent["Tipo"] == "type_id = 2"


def test_set_meta_rejects_unknown_values_and_wrong_state(client, admin_headers):
    job_id = _review_job(client, admin_headers)
    assert client.put(f"/api/jobs/{job_id}/meta", headers=admin_headers, json={"source": "Betamax"}).status_code == 422
    assert client.put(f"/api/jobs/{job_id}/meta", headers=admin_headers, json={"release_type": "Betamax"}).status_code == 422
    assert client.put(f"/api/jobs/{job_id}/meta", headers=admin_headers, json={"resolution": "9999p"}).status_code == 422
    client.post(f"/api/jobs/{job_id}/cancel", headers=admin_headers)
    assert client.put(f"/api/jobs/{job_id}/meta", headers=admin_headers, json={"source": "Encode"}).status_code == 409


@respx.mock
def test_review_of_added_trackers_leaves_out_the_ones_already_uploaded(client, admin_headers):
    job_id = _review_job(client, admin_headers)
    with session_scope() as db:
        job = db.get(Job, job_id)
        job.trackers = ["DONE", "FAKE"]
        job.results = [{"tracker": "DONE", "ok": True}]
    route = respx.get("https://fake.example/api/torrents/filter").mock(return_value=httpx.Response(200, json={"data": []}))
    out = client.post(f"/api/jobs/{job_id}/duplicates", headers=admin_headers, json={}).json()
    assert [r["tracker"] for r in out] == ["FAKE"] and route.called
    shown = client.post(f"/api/jobs/{job_id}/payload", headers=admin_headers, json={}).json()
    assert [t["name"] for t in shown["trackers"]] == ["FAKE"]


@respx.mock
def test_review_of_added_trackers_is_only_about_the_added_ones(client, admin_headers):
    job_id = _review_job(client, admin_headers)
    client.put("/api/settings/trackers/SECOND", headers=admin_headers, json={
        "base_url": "https://second.example", "announce_url": "https://second.example/announce/pk", "api_key": "k2"})
    with session_scope() as db:
        job = db.get(Job, job_id)
        job.trackers = ["SECOND", "FAKE"]
        job.results = [{"tracker": "SECOND", "ok": False}]  # failed earlier: not part of this review
        job.adding = ["FAKE"]
    respx.get("https://fake.example/api/torrents/filter").mock(return_value=httpx.Response(200, json={"data": []}))
    out = client.post(f"/api/jobs/{job_id}/duplicates", headers=admin_headers, json={}).json()
    assert [r["tracker"] for r in out] == ["FAKE"]
    shown = client.post(f"/api/jobs/{job_id}/payload", headers=admin_headers, json={}).json()
    assert [t["name"] for t in shown["trackers"]] == ["FAKE"]


@respx.mock
def test_duplicates_reports_hits_and_unreachable_trackers(client, admin_headers):
    job_id = _review_job(client, admin_headers)
    route = respx.get("https://fake.example/api/torrents/filter").mock(return_value=httpx.Response(
        200, json={"data": [{"attributes": {"name": "movie.2020.1080p.web-dl", "details_link": "https://fake.example/t/9"}}]}))
    hit = client.post(f"/api/jobs/{job_id}/duplicates", headers=admin_headers, json={}).json()
    assert hit == [{"tracker": "FAKE", "duplicate": "https://fake.example/t/9", "error": None}]
    assert route.calls.last.request.method == "GET"  # read-only

    respx.get("https://fake.example/api/torrents/filter").mock(side_effect=httpx.ConnectError("down"))
    down = client.post(f"/api/jobs/{job_id}/duplicates", headers=admin_headers, json={}).json()
    assert down[0]["duplicate"] is None and "no se pudo conectar" in down[0]["error"]

    respx.get("https://fake.example/api/torrents/filter").mock(return_value=httpx.Response(403))
    forbidden = client.post(f"/api/jobs/{job_id}/duplicates", headers=admin_headers, json={}).json()
    assert "HTTP 403" in forbidden[0]["error"] and "API key" in forbidden[0]["error"] and "https://" not in forbidden[0]["error"]

    # a draft rename is what gets compared, so a different name is not a duplicate
    respx.get("https://fake.example/api/torrents/filter").mock(return_value=httpx.Response(
        200, json={"data": [{"attributes": {"name": "movie.2020.1080p.web-dl", "details_link": "x"}}]}))
    other = client.post(f"/api/jobs/{job_id}/duplicates", headers=admin_headers, json={"name": "Movie.2020.Other"}).json()
    assert other[0]["duplicate"] is None
