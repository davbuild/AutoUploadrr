import logging

import pytest

from app import jobs, observability
from app.observability import LogBuffer, RequestStats, redact, render
from app.orm import JobStatus

CSRF = {"X-AUR-CSRF": "1"}


# ---- scrubbing -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    ("GET https://api.imgbb.com/1/upload?key=SECRETKEY123&x=1", "GET https://api.imgbb.com/1/upload?key=***&x=1"),
    ("url https://t.example/api/torrents?api_key=abc123def&page=2", "url https://t.example/api/torrents?api_key=***&page=2"),
    ("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.signature", "Authorization: Bearer ***"),
    ("Basic dXNlcjpwYXNzd29yZA==", "Basic ***"),
    ("announce https://emu.example/announce/0123456789abcdef0123456789abcdef/x", "announce https://emu.example/announce/***/x"),
    ("POST https://api.telegram.org/bot123456:ABCdefGhIjKlMnOpQrStUvWxYz012345/sendMessage", "POST https://api.telegram.org/bot***/sendMessage"),
    ("cookie aur_session=eyJhbGci.abc.def; Path=/", "cookie aur_session=***; Path=/"),
    ("token aur_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789", "token aur_***"),
    ("password=hunter2&user=me", "password=***&user=me"),
])
def test_secrets_are_hidden(raw, expected):
    assert redact(raw) == expected


def test_ordinary_text_is_left_alone():
    text = "Guardado en /data/media/job-7-1700000000 (4.2 GB) en 12 s"
    assert redact(text) == text and redact("") == ""


# ---- the ring buffer ------------------------------------------------------------------------------------------------

def _logger(name="app.test") -> tuple[logging.Logger, LogBuffer]:
    buffer = LogBuffer(capacity=5)
    logger = logging.getLogger(name)
    logger.handlers = [buffer]
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    return logger, buffer


def test_records_are_kept_scrubbed_newest_first_and_bounded():
    logger, buffer = _logger("app.t1")
    for n in range(8):
        logger.info("message %s with key=SECRET%s", n, n)
    found = buffer.search(limit=100)
    assert len(found) == 5 and found[0]["message"] == "message 7 with key=***" and found[-1]["message"] == "message 3 with key=***"
    assert all("SECRET" not in r["message"] for r in found)
    assert {"id", "at", "level", "logger", "message"} <= found[0].keys()
    ids = [r["id"] for r in found]
    assert ids == sorted(ids, reverse=True)


def test_filtering_by_level_and_text():
    logger, buffer = _logger("app.t2")
    logger.info("uploading to EMU")
    logger.warning("tracker NOBS slow")
    logger.error("EMU rejected the upload")
    assert [r["level"] for r in buffer.search(level="error")] == ["ERROR"]
    assert [r["level"] for r in buffer.search(level="warning")] == ["ERROR", "WARNING"]
    assert [r["message"] for r in buffer.search(q="emu")] == ["EMU rejected the upload", "uploading to EMU"]
    assert buffer.search(q="nothing like this") == [] and len(buffer.search(limit=1)) == 1
    assert [r["level"] for r in buffer.search(level="bogus")] == ["ERROR", "WARNING", "INFO"]      # an unknown level filters nothing


def test_a_traceback_is_kept_and_scrubbed():
    logger, buffer = _logger("app.t3")
    try:
        raise RuntimeError("could not reach https://x.example/?token=TOPSECRET")
    except RuntimeError:
        logger.exception("job failed")
    message = buffer.search()[0]["message"]
    assert "job failed" in message and "RuntimeError" in message and "TOPSECRET" not in message


def test_debug_records_are_not_kept():
    logger, buffer = _logger("app.t4")
    logger.debug("too chatty")
    assert buffer.search() == []


def test_a_broken_record_does_not_break_logging():
    logger, buffer = _logger("app.t5")
    logger.info("%s and %s", "only one argument")                  # wrong number of arguments
    logger.info("still fine")
    assert [r["message"] for r in buffer.search()] == ["still fine"]


# ---- request counters and the exposition -------------------------------------------------------------------------

def test_requests_are_counted_by_method_and_status_class():
    stats = RequestStats()
    stats.observe("GET", 200, 0.1)
    stats.observe("GET", 204, 0.1)
    stats.observe("POST", 401, 0.3)
    stats.observe("BREW", 500, 0.0)
    assert stats.count[("GET", "2xx")] == 2 and stats.count[("POST", "4xx")] == 1 and stats.count[("OTHER", "5xx")] == 1
    assert stats.seconds_count == 4 and round(stats.seconds_sum, 1) == 0.5


def test_the_exposition_is_valid_prometheus_text():
    stats = RequestStats()
    stats.observe("GET", 200, 0.25)
    text = render(info={"version": "0.2.0", "commit": "abc"}, jobs={"done": 3, "failed": 1}, results=[("EMU", "ok", 5), ('N"B', "failed", 1)],
                  queue={"waiting": 2, "paused": True, "active": {"uploads": 1}}, disk=(100, 400),
                  requests=stats, sessions=2)
    lines = text.splitlines()
    assert text.endswith("\n") and "# TYPE aur_jobs gauge" in lines and 'aur_jobs{status="done"} 3' in lines
    assert 'aur_info{version="0.2.0",commit="abc"} 1' in lines and "aur_queue_paused 1" in lines and 'aur_stage_active{stage="upload"} 1' in lines
    assert 'aur_tracker_results{tracker="N\\"B",result="failed"} 1' in lines                       # quotes in a name are escaped
    assert 'aur_http_requests_total{method="GET",status="2xx"} 1' in lines and "aur_http_request_seconds_count 1" in lines
    assert "aur_disk_free_bytes 100" in lines and "aur_sessions 2" in lines
    for line in lines:                                   # every sample line is `name{labels} number`
        assert line.startswith("#") or len(line.rsplit(" ", 1)) == 2 and float(line.rsplit(" ", 1)[1]) >= 0


# ---- the endpoints --------------------------------------------------------------------------------------------------

def test_metrics_report_the_real_state(client, admin_headers):
    client.post("/api/queue/pause", headers=admin_headers)
    for status, results in ((JobStatus.DONE, [{"tracker": "EMU", "ok": True}, {"tracker": "NOBS", "ok": False}]), (JobStatus.FAILED, [])):
        job_id = jobs.new_job(created_by=1, source="/m/x.mkv", trackers=["EMU"])
        jobs.update_job(job_id, status=status.value, results=results)
    dry = jobs.new_job(created_by=1, source="/m/y.mkv", trackers=["EMU"], dry_run=True)
    jobs.update_job(dry, status="done", results=[{"tracker": "DRY", "ok": True}])
    out = client.get("/api/metrics", headers=admin_headers)
    assert out.status_code == 200 and out.headers["content-type"].startswith("text/plain")
    lines = out.text.splitlines()
    assert 'aur_jobs{status="done"} 2' in lines and 'aur_jobs{status="failed"} 1' in lines
    assert 'aur_tracker_results{tracker="EMU",result="ok"} 1' in lines and 'aur_tracker_results{tracker="NOBS",result="failed"} 1' in lines
    assert not any('tracker="DRY"' in line for line in lines)                                           # dry runs never reach a tracker
    assert "aur_queue_paused 1" in lines and "aur_sessions 1" in lines
    assert any(line.startswith("aur_http_requests_total{") for line in lines) and any(line.startswith("aur_uptime_seconds ") for line in lines)
    assert not any(secret in out.text for secret in ("password", "api_key", "aur_session=", "Bearer", "eyJ"))


def test_the_request_counters_grow_with_traffic(client, admin_headers):
    def total():
        text = client.get("/api/metrics", headers=admin_headers).text
        return sum(float(line.rsplit(" ", 1)[1]) for line in text.splitlines() if line.startswith("aur_http_requests_total{"))

    before = total()
    for _ in range(3):
        client.get("/api/queue", headers=admin_headers)
    assert total() >= before + 3


def test_metrics_are_for_administrators_and_their_api_tokens_only(client, admin_headers):
    assert client.get("/api/metrics").status_code == 401
    token = client.post("/api/tokens", headers=admin_headers, json={"name": "prometheus"}).json()["token"]
    assert client.get("/api/metrics", headers={"Authorization": f"Bearer {token}"}).status_code == 200      # what a scrape job sends
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    user = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]}
    assert client.get("/api/metrics", headers=user).status_code == 403
    user_token = client.post("/api/tokens", headers=user, json={"name": "x"}).json()["token"]
    assert client.get("/api/metrics", headers={"Authorization": f"Bearer {user_token}"}).status_code == 403


def test_the_server_log_shows_what_the_app_did_and_hides_secrets(client, admin_headers):
    observability.install_logging()
    logging.getLogger("app.probe").warning("calling https://t.example/api?api_key=TRACKERSECRET failed")
    logging.getLogger("app.probe").info("a calm message")
    rows = client.get("/api/logs", headers=admin_headers, params={"q": "probe"}).json()
    assert [r["level"] for r in rows] == ["INFO", "WARNING"] and all("TRACKERSECRET" not in r["message"] for r in rows)
    warnings = client.get("/api/logs", headers=admin_headers, params={"level": "warning", "q": "probe"}).json()
    assert [r["level"] for r in warnings] == ["WARNING"] and "api_key=***" in warnings[0]["message"]


def test_the_log_can_be_downloaded_as_text(client, admin_headers):
    observability.install_logging()
    logging.getLogger("app.probe").error("download me")
    out = client.get("/api/logs/download", headers=admin_headers)
    assert out.status_code == 200 and "autouploadrr.log" in out.headers["content-disposition"]
    assert "ERROR   app.probe: download me" in out.text


def test_log_endpoints_validate_and_need_an_admin(client, admin_headers):
    assert client.get("/api/logs", headers=admin_headers, params={"level": "debug"}).status_code == 422
    assert client.get("/api/logs", headers=admin_headers, params={"limit": 0}).status_code == 422
    assert client.get("/api/logs").status_code == 401 and client.get("/api/logs/download").status_code == 401
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    user = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]}
    assert client.get("/api/logs", headers=user).status_code == 403
    token = client.post("/api/tokens", headers=admin_headers, json={"name": "x"}).json()["token"]
    assert client.get("/api/logs", headers={"Authorization": f"Bearer {token}"}).status_code == 403          # tokens may scrape metrics, not read logs


def test_chatty_libraries_are_quieted():
    observability.install_logging()
    for name in ("uvicorn.access", "httpx", "httpcore"):
        assert logging.getLogger(name).level == logging.WARNING
