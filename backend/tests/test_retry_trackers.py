import shutil
import subprocess
import time

import httpx
import pytest
import respx

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg needed for the sample video")

TWO_TRACKERS = """
config = {'TRACKERS': {
  'ONE': {'announce_url': 'https://one.example/announce/pk1', 'api_key': 'key-one'},
  'TWO': {'announce_url': 'https://two.example/announce/pk2', 'api_key': 'key-two'},
}}
"""
OK = {"success": True, "data": "https://one.example/t/1"}


def _wait(client, headers, job_id, wanted=("done", "failed")):
    state = {}
    for _ in range(120):
        state = client.get(f"/api/jobs/{job_id}", headers=headers).json()
        if state["status"] in wanted:
            break
        time.sleep(0.5)
    return state


def _real_upload_job(client, headers, tmp_path, trackers):
    client.post("/api/settings/import", headers=headers, json={"content": TWO_TRACKERS})
    client.put("/api/settings/general", headers=headers, json={"tracker_retries": 0})   # these tests are about the manual retry
    media = tmp_path / "data" / "media"
    media.mkdir(parents=True, exist_ok=True)
    video = media / "Some.Movie.2020.1080p.WEB-DL.H.264-GRP.mkv"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=10", str(video)],
                   check=True, capture_output=True)
    resp = client.post("/api/jobs", headers=headers,
                       json={"source": str(video), "trackers": trackers, "dry_run": False, "review": False})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


@respx.mock(assert_all_called=False)
def test_retry_only_redoes_the_trackers_that_failed(respx_mock, client, admin_headers, tmp_path):
    respx_mock.route(host="127.0.0.1").pass_through()
    for host in ("one", "two"):
        respx_mock.get(f"https://{host}.example/api/torrents/filter").mock(return_value=httpx.Response(200, json={"data": []}))
    one = respx_mock.post("https://one.example/api/torrents/upload").mock(return_value=httpx.Response(200, json=OK))
    two = respx_mock.post("https://two.example/api/torrents/upload").mock(side_effect=[
        httpx.Response(500, json={"success": False, "message": "boom"}),
        httpx.Response(200, json={"success": True, "data": "https://two.example/t/9"}),
    ])

    job_id = _real_upload_job(client, admin_headers, tmp_path, ["ONE", "TWO"])
    first = _wait(client, admin_headers, job_id)
    assert first["status"] == "done"  # one tracker worked, so the job counts as done
    assert [(r["tracker"], r["ok"]) for r in first["results"]] == [("ONE", True), ("TWO", False)]

    retry = client.post(f"/api/jobs/{job_id}/retry", headers=admin_headers)
    assert retry.status_code == 200 and retry.json()["status"] == "queued"
    second = _wait(client, admin_headers, job_id)
    assert second["status"] == "done"
    assert [(r["tracker"], r["ok"]) for r in second["results"]] == [("ONE", True), ("TWO", True)]
    assert second["results"][1]["url"] == "https://two.example/t/9"

    assert one.call_count == 1, "the tracker that had already worked must not be uploaded to again"
    assert two.call_count == 2
    events = [e["message"] for e in client.get(f"/api/jobs/{job_id}/events", headers=admin_headers).json()]
    assert any("Reintentando los trackers fallidos: TWO" in m for m in events)
    assert any("Ya subido, no se repite: ONE" in m for m in events)


@respx.mock(assert_all_called=False)
def test_retry_is_refused_when_nothing_failed_or_the_job_is_running(respx_mock, client, admin_headers, tmp_path):
    respx_mock.route(host="127.0.0.1").pass_through()
    respx_mock.get("https://one.example/api/torrents/filter").mock(return_value=httpx.Response(200, json={"data": []}))
    respx_mock.post("https://one.example/api/torrents/upload").mock(return_value=httpx.Response(200, json=OK))
    job_id = _real_upload_job(client, admin_headers, tmp_path, ["ONE"])
    assert _wait(client, admin_headers, job_id)["status"] == "done"
    denied = client.post(f"/api/jobs/{job_id}/retry", headers=admin_headers)
    assert denied.status_code == 409 and "trackers fallidos" in denied.json()["detail"]


@respx.mock(assert_all_called=False)
def test_a_failed_job_keeps_retrying_everything(respx_mock, client, admin_headers, tmp_path):
    respx_mock.route(host="127.0.0.1").pass_through()
    respx_mock.get("https://one.example/api/torrents/filter").mock(return_value=httpx.Response(200, json={"data": []}))
    route = respx_mock.post("https://one.example/api/torrents/upload").mock(side_effect=[
        httpx.Response(500, json={"success": False, "message": "boom"}), httpx.Response(200, json=OK)])
    job_id = _real_upload_job(client, admin_headers, tmp_path, ["ONE"])
    assert _wait(client, admin_headers, job_id)["status"] == "failed"
    client.post(f"/api/jobs/{job_id}/retry", headers=admin_headers)
    final = _wait(client, admin_headers, job_id)
    assert final["status"] == "done" and final["error"] is None and route.call_count == 2


# ---- uploading a finished job to another tracker --------------------------------------------------------------------------

def _two_trackers_mocked(respx_mock):
    respx_mock.route(host="127.0.0.1").pass_through()
    for host in ("one", "two"):
        respx_mock.get(f"https://{host}.example/api/torrents/filter").mock(return_value=httpx.Response(200, json={"data": []}))
    one = respx_mock.post("https://one.example/api/torrents/upload").mock(return_value=httpx.Response(200, json=OK))
    two = respx_mock.post("https://two.example/api/torrents/upload").mock(
        return_value=httpx.Response(200, json={"success": True, "data": "https://two.example/t/9"}))
    return one, two


@respx.mock(assert_all_called=False)
def test_a_finished_job_can_go_to_another_tracker_without_repeating_the_first(respx_mock, client, admin_headers, tmp_path):
    one, two = _two_trackers_mocked(respx_mock)
    job_id = _real_upload_job(client, admin_headers, tmp_path, ["ONE"])
    assert _wait(client, admin_headers, job_id)["status"] == "done"

    added = client.post(f"/api/jobs/{job_id}/trackers", headers=admin_headers, json={"trackers": ["TWO"], "review": False})
    assert added.status_code == 200, added.text
    assert added.json()["trackers"] == ["ONE", "TWO"]
    final = _wait(client, admin_headers, job_id)
    assert final["status"] == "done"
    assert [(r["tracker"], r["ok"]) for r in final["results"]] == [("ONE", True), ("TWO", True)]
    assert one.call_count == 1, "the tracker that had already worked must not be uploaded to again"
    assert two.call_count == 1
    events = [e["message"] for e in client.get(f"/api/jobs/{job_id}/events", headers=admin_headers).json()]
    assert any("Subir también a: TWO" in m for m in events) and any("Ya subido, no se repite: ONE" in m for m in events)


@respx.mock(assert_all_called=False)
def test_the_new_tracker_waits_for_a_review_by_default(respx_mock, client, admin_headers, tmp_path):
    one, two = _two_trackers_mocked(respx_mock)
    job_id = _real_upload_job(client, admin_headers, tmp_path, ["ONE"])
    assert _wait(client, admin_headers, job_id)["status"] == "done"

    waiting = client.post(f"/api/jobs/{job_id}/trackers", headers=admin_headers, json={"trackers": ["TWO"]}).json()
    assert waiting["status"] == "awaiting_review" and two.call_count == 0
    approved = client.post(f"/api/jobs/{job_id}/approve", headers=admin_headers, json={"descriptions": {"TWO": "Texto solo para TWO"}})
    assert approved.status_code == 200, approved.text
    final = _wait(client, admin_headers, job_id)
    assert final["status"] == "done" and two.call_count == 1 and one.call_count == 1
    assert final["trackers"] == ["ONE", "TWO"] and [(r["tracker"], r["ok"]) for r in final["results"]] == [("ONE", True), ("TWO", True)], final
    assert b"Texto solo para TWO" in two.calls.last.request.content


@respx.mock(assert_all_called=False)
def test_approving_only_the_new_tracker_does_not_drop_the_one_that_already_worked(respx_mock, client, admin_headers, tmp_path):
    one, two = _two_trackers_mocked(respx_mock)
    job_id = _real_upload_job(client, admin_headers, tmp_path, ["ONE"])
    assert _wait(client, admin_headers, job_id)["status"] == "done"
    waiting = client.post(f"/api/jobs/{job_id}/trackers", headers=admin_headers, json={"trackers": ["TWO"]}).json()
    assert waiting["adding"] == ["TWO"]

    approved = client.post(f"/api/jobs/{job_id}/approve", headers=admin_headers, json={"trackers": ["TWO"]})
    assert approved.status_code == 200, approved.text
    final = _wait(client, admin_headers, job_id)
    assert final["trackers"] == ["ONE", "TWO"] and final["adding"] is None
    assert [(r["tracker"], r["ok"]) for r in final["results"]] == [("ONE", True), ("TWO", True)]
    assert one.call_count == 1 and two.call_count == 1


@respx.mock(assert_all_called=False)
def test_an_upload_lost_from_a_job_is_recovered_from_its_log(respx_mock, client, admin_headers, tmp_path):
    _two_trackers_mocked(respx_mock)
    job_id = _real_upload_job(client, admin_headers, tmp_path, ["ONE"])
    assert _wait(client, admin_headers, job_id)["status"] == "done"
    assert client.post(f"/api/jobs/{job_id}/recover-results", headers=admin_headers).status_code == 404   # nothing lost

    from app import jobs as jobs_db
    lost = jobs_db.get_job(job_id).results[0]
    jobs_db.update_job(job_id, trackers=["TWO"], results=[])                                              # what the old bug left behind
    fixed = client.post(f"/api/jobs/{job_id}/recover-results", headers=admin_headers)
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["trackers"] == ["ONE", "TWO"] and [(r["tracker"], r["url"]) for r in fixed.json()["results"]] == [("ONE", lost["url"])]


@respx.mock(assert_all_called=False)
def test_adding_a_tracker_is_refused_when_it_makes_no_sense(respx_mock, client, admin_headers, tmp_path):
    _two_trackers_mocked(respx_mock)
    job_id = _real_upload_job(client, admin_headers, tmp_path, ["ONE"])
    assert _wait(client, admin_headers, job_id)["status"] == "done"
    url = f"/api/jobs/{job_id}/trackers"

    again = client.post(url, headers=admin_headers, json={"trackers": ["ONE"]})
    assert again.status_code == 409 and "ya está en este trabajo" in again.json()["detail"]
    unknown = client.post(url, headers=admin_headers, json={"trackers": ["NOPE"]})
    assert unknown.status_code == 422 and "no está configurado" in unknown.json()["detail"]
    assert client.post(url, headers=admin_headers, json={"trackers": []}).status_code == 422
    assert client.get(f"/api/jobs/{job_id}", headers=admin_headers).json()["trackers"] == ["ONE"]     # nothing changed

    client.post(f"/api/jobs/{job_id}/trackers", headers=admin_headers, json={"trackers": ["TWO"]})      # now waiting for review
    busy = client.post(url, headers=admin_headers, json={"trackers": ["TWO"]})
    assert busy.status_code == 409 and "completado" in busy.json()["detail"]
