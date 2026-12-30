from pathlib import Path

import httpx
import respx

from app.db import session_scope
from app.orm import Job, JobStatus
from app.uploader.description import base_description, final_description
from app.uploader.models import MediaKind, MediaMetadata, Release
from app.uploader.trackers.unit3d import Unit3dConfig, Unit3dTracker, payload_preview

TWO = """
config = {'TRACKERS': {
  'ONE': {'announce_url': 'https://one.example/announce/pk1', 'api_key': 'key-one', 'signature': '[i]sig one[/i]'},
  'TWO': {'announce_url': 'https://two.example/announce/pk2', 'api_key': 'key-two', 'signature': '[i]sig two[/i]'},
}}
"""


def _cfg(name="T", **kw):
    return Unit3dConfig(name=name, base_url=f"https://{name.lower()}.example", api_key="k",
                        announce_url=f"https://{name.lower()}.example/a/p", **kw)


def _release(**kw) -> Release:
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="M", year=2020, tmdb_id=1, imdb_id=99, resolution="1080p",
                         source="WEB-DL", overview="Shared plot.")
    return Release(path=Path("/x"), meta=meta, name="M.2020.1080p.WEB-DL", **kw)


# ---- precedence -------------------------------------------------------------------------------------

def test_a_trackers_own_text_beats_the_shared_one_which_beats_the_generated_one():
    generated = _release()
    assert base_description(generated, "ONE") == "Shared plot."
    shared = _release(description="Shared by hand")
    assert base_description(shared, "ONE") == "Shared by hand"
    own = _release(description="Shared by hand", description_overrides={"ONE": "Only for one"})
    assert base_description(own, "ONE") == "Only for one"
    assert base_description(own, "TWO") == "Shared by hand" and base_description(own) == "Shared by hand"


def test_signature_is_still_appended_to_a_custom_text_and_empty_custom_text_is_respected():
    release = _release(description_overrides={"ONE": "Custom", "TWO": ""})
    assert final_description(release, "SIG", tracker="ONE") == "Custom\n\nSIG"
    assert final_description(release, "SIG", tracker="TWO") == "SIG"          # blank on purpose, not regenerated
    assert final_description(release, "SIG", tracker="THREE").startswith("Shared plot.")


@respx.mock
async def test_the_upload_sends_each_tracker_its_own_description():
    route = respx.post("https://one.example/api/torrents/upload").mock(
        return_value=httpx.Response(200, json={"success": True, "data": "https://one.example/t/1"}))
    torrent = Path(__file__).parent / "_own.torrent"
    torrent.write_bytes(b"d4:infod4:name1:xee")
    try:
        release = _release(description_overrides={"ONE": "Custom for ONE"}, torrent_path=torrent)
        result = await Unit3dTracker(_cfg("ONE", signature="[b]sig[/b]")).upload(release)
    finally:
        torrent.unlink(missing_ok=True)
    assert result.ok
    body = route.calls.last.request.content.decode(errors="replace")
    assert "Custom for ONE\r\n\r\n[b]sig[/b]" in body or "Custom for ONE\n\n[b]sig[/b]" in body
    assert "Shared plot." not in body


# ---- tracker rules ---------------------------------------------------------------------------------

def test_each_rule_reports_only_when_it_is_broken():
    release = _release(screenshot_urls=["https://i/1.png"])
    assert payload_preview(_cfg(), release, False)["problems"] == []          # no rules, no problems

    strict = _cfg(require_imdb=True, min_description_chars=500, max_name_length=10, min_screenshots=3)
    no_imdb = release.model_copy(update={"meta": release.meta.model_copy(update={"imdb_id": None})})
    problems = " | ".join(payload_preview(strict, no_imdb, False)["problems"])
    for expected in ("al menos 3 capturas", "ID de IMDb", "al menos 500 caracteres", "hasta 10 caracteres"):
        assert expected in problems, expected
    # with an IMDb id present the IMDb rule stays quiet while the others still speak
    with_imdb = " | ".join(payload_preview(strict, release, False)["problems"])
    assert "IMDb" not in with_imdb and "al menos 3 capturas" in with_imdb

    long_text = "x" * 600
    ok = release.model_copy(update={"description": long_text, "name": "short", "screenshot_urls": ["a", "b", "c"]})
    assert payload_preview(strict, ok, False)["problems"] == []


def test_the_description_rule_measures_that_trackers_own_text():
    rule = _cfg("ONE", min_description_chars=100)
    short_shared = _release(description="short")
    assert any("al menos 100" in p for p in payload_preview(rule, short_shared, False)["problems"])
    long_own = _release(description="short", description_overrides={"ONE": "y" * 150})
    assert not any("al menos 100" in p for p in payload_preview(rule, long_own, False)["problems"])
    rows = {f["label"]: f["value"] for f in payload_preview(rule, long_own, False)["fields"]}
    assert "propia de este tracker" in rows["Descripción"]


# ---- API ------------------------------------------------------------------------------------------

def _review_job(client, headers) -> int:
    client.post("/api/settings/import", headers=headers, json={"content": TWO})
    me = client.get("/api/auth/me", headers=headers).json()["id"]
    release = _release(screenshot_urls=["https://i/1.png"]).model_dump(mode="json")
    with session_scope() as db:
        job = Job(created_by=me, source="/data/x.mkv", trackers=["ONE", "TWO"],
                  status=JobStatus.AWAITING_REVIEW.value, stage="publish", release=release)
        db.add(job)
        db.flush()
        return job.id


def test_preview_renders_a_draft_per_tracker_without_saving(client, admin_headers):
    job_id = _review_job(client, admin_headers)
    out = client.post(f"/api/jobs/{job_id}/preview", headers=admin_headers,
                      json={"descriptions": {"ONE": "Just for one"}}).json()
    by = {t["name"]: t for t in out["trackers"]}
    assert by["ONE"]["bbcode"] == "Just for one\n\n[i]sig one[/i]" and by["ONE"]["custom"] is True and by["ONE"]["base"] == "Just for one"
    assert by["TWO"]["custom"] is False and by["TWO"]["bbcode"].startswith("Shared plot.")
    assert by["TWO"]["signature"] == "[i]sig two[/i]"
    stored = client.get(f"/api/jobs/{job_id}", headers=admin_headers).json()["release"]
    assert stored["description_overrides"] == {}


def test_approving_saves_the_per_tracker_texts_and_null_removes_one(client, admin_headers):
    job_id = _review_job(client, admin_headers)
    done = client.post(f"/api/jobs/{job_id}/approve", headers=admin_headers,
                       json={"descriptions": {"ONE": "own one", "TWO": "own two"}}).json()
    assert done["release"]["description_overrides"] == {"ONE": "own one", "TWO": "own two"}
    events = [e["message"] for e in client.get(f"/api/jobs/{job_id}/events", headers=admin_headers).json()]
    assert any(m.startswith("Descripción propia editada: ONE, TWO") for m in events)

    with session_scope() as db:                       # back to review to check the removal path
        db.get(Job, job_id).status = JobStatus.AWAITING_REVIEW.value
    again = client.post(f"/api/jobs/{job_id}/approve", headers=admin_headers, json={"descriptions": {"ONE": None}}).json()
    assert again["release"]["description_overrides"] == {"TWO": "own two"}


def test_approving_with_a_subset_drops_the_other_trackers(client, admin_headers):
    job_id = _review_job(client, admin_headers)
    for bad in ([], ["NOPE"]):
        assert client.post(f"/api/jobs/{job_id}/approve", headers=admin_headers, json={"trackers": bad}).status_code == 422
    assert client.get(f"/api/jobs/{job_id}", headers=admin_headers).json()["status"] == "awaiting_review"   # nothing happened
    out = client.post(f"/api/jobs/{job_id}/approve", headers=admin_headers, json={"trackers": ["TWO"]}).json()
    assert out["trackers"] == ["TWO"]
    events = [e["message"] for e in client.get(f"/api/jobs/{job_id}/events", headers=admin_headers).json()]
    assert any(m.startswith("Solo se sube a: TWO") for m in events)


def test_bad_per_tracker_input_is_refused(client, admin_headers):
    job_id = _review_job(client, admin_headers)
    unknown = client.post(f"/api/jobs/{job_id}/preview", headers=admin_headers, json={"descriptions": {"NOPE": "x"}})
    assert unknown.status_code == 422
    too_long = client.post(f"/api/jobs/{job_id}/preview", headers=admin_headers, json={"descriptions": {"ONE": "x" * 20_001}})
    assert too_long.status_code == 422
    many = {f"T{i}": "x" for i in range(31)}
    assert client.post(f"/api/jobs/{job_id}/approve", headers=admin_headers, json={"descriptions": many}).status_code == 422
    assert client.get(f"/api/jobs/{job_id}", headers=admin_headers).json()["status"] == "awaiting_review"   # nothing happened


def test_payload_endpoint_includes_the_rules_and_the_custom_text(client, admin_headers):
    job_id = _review_job(client, admin_headers)
    client.put("/api/settings/trackers/ONE", headers=admin_headers,
               json={"base_url": "https://one.example", "min_description_chars": 300, "require_imdb": True, "max_name_length": 5})
    out = client.post(f"/api/jobs/{job_id}/payload", headers=admin_headers, json={"descriptions": {"ONE": "z" * 400}}).json()
    one = next(t for t in out["trackers"] if t["name"] == "ONE")
    assert not any("al menos 300" in p for p in one["problems"])           # the own 400-character text satisfies it
    assert any("hasta 5 caracteres" in p for p in one["problems"])
    assert not any("IMDb" in p for p in one["problems"])                   # this release has an IMDb id


def test_rules_roundtrip_in_settings(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": TWO})
    body = {"base_url": "https://one.example", "require_imdb": True, "min_description_chars": 250, "max_name_length": 120}
    assert client.put("/api/settings/trackers/ONE", headers=admin_headers, json=body).status_code == 200
    detail = client.get("/api/settings/trackers/ONE", headers=admin_headers).json()
    assert (detail["require_imdb"], detail["min_description_chars"], detail["max_name_length"]) == (True, 250, 120)
    client.put("/api/settings/trackers/ONE", headers=admin_headers, json={"base_url": "https://one.example"})
    kept = client.get("/api/settings/trackers/ONE", headers=admin_headers).json()
    assert (kept["require_imdb"], kept["min_description_chars"], kept["max_name_length"]) == (True, 250, 120)   # omitted = kept
    for bad in ({"min_description_chars": -1}, {"min_description_chars": 20001}, {"max_name_length": 501}):
        assert client.put("/api/settings/trackers/ONE", headers=admin_headers, json={"base_url": "https://one.example", **bad}).status_code == 422
