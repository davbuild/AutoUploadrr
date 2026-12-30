from datetime import UTC, datetime, timedelta

import pytest

from app import jobs
from app.orm import JobStatus
from app.statistics import Row, normalize_error, overview

NOW = datetime(2026, 3, 10, 15, 0, tzinfo=UTC)


def _row(status="done", *, days_ago=0, started_hours_before=1.0, dry_run=False, error=None, results=None):
    finished = NOW - timedelta(days=days_ago)
    return Row(status, dry_run, finished - timedelta(hours=started_hours_before), finished, error, results or [])


def _ok(tracker):
    return {"tracker": tracker, "ok": True, "url": "https://x/1"}


def _bad(tracker, error="HTTP 422: nombre duplicado"):
    return {"tracker": tracker, "ok": False, "error": error}


# ---- the numbers ----------------------------------------------------------------------------------------------------

def test_days_are_filled_in_oldest_first_even_when_nothing_happened():
    out = overview([], 7, NOW)
    assert [d["date"] for d in out["per_day"]] == [f"2026-03-{n:02d}" for n in range(4, 11)]
    assert all(d["done"] == 0 and d["failed"] == 0 for d in out["per_day"])
    assert out["totals"]["avg_done_seconds"] is None and out["top_errors"] == [] and out["per_tracker"] == []


def test_jobs_are_counted_on_the_day_they_finished():
    rows = [_row("done"), _row("done"), _row("failed"), _row("done", days_ago=2), _row("failed", days_ago=6), _row("cancelled")]
    out = overview(rows, 7, NOW)
    by_date = {d["date"]: d for d in out["per_day"]}
    assert by_date["2026-03-10"] == {"date": "2026-03-10", "done": 2, "failed": 1}
    assert by_date["2026-03-08"]["done"] == 1 and by_date["2026-03-04"]["failed"] == 1
    assert out["totals"]["done"] == 3 and out["totals"]["failed"] == 2 and out["totals"]["cancelled"] == 1


def test_things_outside_the_window_or_unfinished_are_ignored():
    rows = [_row("done", days_ago=8), _row("queued"), _row("uploading"), _row("awaiting_review"), _row("done", days_ago=6)]
    out = overview(rows, 7, NOW)
    assert out["totals"]["done"] == 1 and sum(d["done"] for d in out["per_day"]) == 1


def test_the_average_time_of_completed_jobs():
    out = overview([_row(started_hours_before=1), _row(started_hours_before=3), _row("failed", started_hours_before=50)], 7, NOW)
    assert out["totals"]["avg_done_seconds"] == 2 * 3600


def test_trackers_are_ranked_by_how_much_they_were_used_and_dry_runs_never_count():
    rows = [
        _row(results=[_ok("EMU"), _bad("NOBS")]), _row(results=[_ok("EMU"), _ok("NOBS")]), _row(results=[_ok("EMU")]),
        _row(dry_run=True, results=[_ok("DRY"), _bad("DRY")]),
    ]
    out = overview(rows, 7, NOW)
    assert out["per_tracker"] == [{"tracker": "EMU", "ok": 3, "failed": 0}, {"tracker": "NOBS", "ok": 1, "failed": 1}]
    assert out["totals"]["uploads_ok"] == 4 and out["totals"]["uploads_failed"] == 1


def test_a_missing_tracker_name_does_not_crash():
    assert overview([_row(results=[{"ok": True}])], 7, NOW)["per_tracker"] == [{"tracker": "?", "ok": 1, "failed": 0}]


def test_errors_are_grouped_across_ids_and_urls_and_ranked():
    rows = [
        _row("failed", error="No TMDb match for 'Foo' (None)"), _row("failed", error="No TMDb match for 'Foo' (None)"),
        _row("failed", error="Guardado en /data/media/job-7-1700000000 falló con código 1"),
        _row("failed", error="Guardado en /data/media/job-12-1700000999 falló con código 1"),
        _row("failed", error="Guardado en /data/media/job-12-1700000999 falló con código 1"),
        _row(results=[_bad("EMU", "HTTP 422: dup https://emu.example/t/55"), _bad("EMU", "HTTP 422: dup https://emu.example/t/99")]),
    ]
    out = overview(rows, 7, NOW)
    messages = {e["message"]: e["count"] for e in out["top_errors"]}
    assert messages["No TMDb match for 'Foo' (None)"] == 2
    assert messages["Guardado en /data/media/job-#-# falló con código #"] == 3
    assert messages["EMU: HTTP #: dup <url>"] == 2
    assert out["top_errors"][0]["count"] == 3


def test_only_the_top_few_errors_are_kept():
    rows = [_row("failed", error=f"error type {chr(97 + i)}" + "x" * i) for i in range(9)]
    assert len(overview(rows, 7, NOW)["top_errors"]) == 5


@pytest.mark.parametrize("raw, expected", [
    ("Error 500 at https://a.b/c?d=1", "Error # at <url>"),
    ("  lots   of\n spaces ", "lots of spaces"),
    ("x" * 300, "x" * 99 + "…"),
])
def test_normalize_error(raw, expected):
    assert normalize_error(raw) == expected


def test_naive_datetimes_from_the_database_are_read_as_utc():
    row = Row("done", False, datetime(2026, 3, 10, 13, 0), datetime(2026, 3, 10, 14, 0), None, [])
    assert overview([row], 3, NOW)["totals"]["avg_done_seconds"] == 3600


# ---- the endpoint ----------------------------------------------------------------------------------------------------

def _job(owner, status, **fields):
    job_id = jobs.new_job(created_by=owner, source="/media/x.mkv", trackers=["T"])
    jobs.update_job(job_id, status=status.value, **fields)
    return job_id


def test_the_endpoint_counts_my_jobs_and_an_admin_sees_everyones(client, admin_headers):
    client.post("/api/queue/pause", headers=admin_headers)
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    uid = next(u["id"] for u in client.get("/api/users", headers=admin_headers).json() if u["email"] == "u@example.com")
    _job(uid, JobStatus.DONE, results=[_ok("EMU")])
    _job(1, JobStatus.DONE, results=[_ok("EMU"), _bad("NOBS")])
    _job(1, JobStatus.FAILED, error="boom 42")
    mine = client.get("/api/stats/overview", headers={"Authorization": f"Bearer {token}"}).json()
    everyone = client.get("/api/stats/overview", headers=admin_headers).json()
    assert mine["totals"]["done"] == 1 and mine["per_tracker"] == [{"tracker": "EMU", "ok": 1, "failed": 0}]
    assert everyone["totals"]["done"] == 2 and everyone["totals"]["failed"] == 1
    assert {e["message"] for e in everyone["top_errors"]} == {"boom #", "NOBS: HTTP #: nombre duplicado"}
    assert len(everyone["per_day"]) == 30 and everyone["per_day"][-1]["done"] == 2


def test_the_window_is_validated_and_the_endpoint_needs_a_login(client, admin_headers):
    assert len(client.get("/api/stats/overview", headers=admin_headers, params={"days": 7}).json()["per_day"]) == 7
    for bad in (0, 366, "x"):
        assert client.get("/api/stats/overview", headers=admin_headers, params={"days": bad}).status_code == 422
    assert client.get("/api/stats/overview").status_code == 401
    token = client.post("/api/tokens", headers=admin_headers, json={"name": "x"}).json()["token"]
    assert client.get("/api/stats/overview", headers={"Authorization": f"Bearer {token}"}).status_code == 403
