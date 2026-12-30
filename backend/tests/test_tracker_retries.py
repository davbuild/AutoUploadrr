import httpx
import pytest
import respx

from app.uploader.models import MediaKind, MediaMetadata, Release, TrackerResult
from app.uploader.pipeline import UploadPipeline
from app.uploader.retry import TrackerUnavailable, classify, retry_call
from app.uploader.trackers import Unit3dConfig, Unit3dTracker
from app.uploader.trackers.base import Tracker

CONNECT = httpx.ConnectError("refused")
READ = httpx.ReadTimeout("slow")


def _status_error(code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://t.example/x")
    return httpx.HTTPStatusError("boom", request=request, response=httpx.Response(code, request=request))


class Script:
    """Calls that fail or succeed in a fixed order, and a sleep that records instead of waiting."""

    def __init__(self, *outcomes):
        self.outcomes, self.calls, self.slept = list(outcomes), 0, []

    async def __call__(self):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    async def sleep(self, seconds):
        self.slept.append(seconds)


# ---- classification ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("exc, kind", [
    (CONNECT, "safe"), (httpx.ConnectTimeout("t"), "safe"), (httpx.PoolTimeout("p"), "safe"),
    (TrackerUnavailable(503, "x"), "safe"), (TrackerUnavailable(429, "x"), "safe"),
    (TrackerUnavailable(500, "x"), "ambiguous"), (TrackerUnavailable(502, "x"), "ambiguous"), (TrackerUnavailable(504, "x"), "ambiguous"),
    (READ, "ambiguous"), (httpx.ReadError("r"), "ambiguous"),
    (_status_error(503), "safe"), (_status_error(404), None), (_status_error(401), None),
    (ValueError("nope"), None),
])
def test_what_counts_as_transient(exc, kind):
    assert classify(exc) == kind


# ---- retry_call --------------------------------------------------------------------------------------------------

async def test_a_call_that_works_is_not_repeated():
    s = Script("ok")
    assert await retry_call(s, retries=3, delay=5, idempotent=True, sleep=s.sleep) == "ok"
    assert s.calls == 1 and s.slept == []


async def test_reads_are_repeated_with_a_doubling_wait_until_they_work():
    s = Script(CONNECT, _status_error(502), READ, "ok")
    waits = []
    out = await retry_call(s, retries=3, delay=5, idempotent=True, sleep=s.sleep, on_wait=lambda e, n, w: waits.append((type(e).__name__, n, w)))
    assert out == "ok" and s.calls == 4 and s.slept == [5, 10, 20]
    assert waits == [("ConnectError", 1, 5), ("HTTPStatusError", 2, 10), ("ReadTimeout", 3, 20)]


async def test_it_gives_up_after_the_configured_number_and_raises_the_last_error():
    s = Script(CONNECT, CONNECT, CONNECT)
    with pytest.raises(httpx.ConnectError):
        await retry_call(s, retries=2, delay=1, idempotent=True, sleep=s.sleep)
    assert s.calls == 3 and s.slept == [1, 2]


async def test_zero_retries_means_one_attempt():
    s = Script(CONNECT)
    with pytest.raises(httpx.ConnectError):
        await retry_call(s, retries=0, delay=1, idempotent=True, sleep=s.sleep)
    assert s.calls == 1 and s.slept == []


async def test_errors_that_will_not_pass_are_not_repeated():
    s = Script(_status_error(401))
    with pytest.raises(httpx.HTTPStatusError):
        await retry_call(s, retries=3, delay=1, idempotent=True, sleep=s.sleep)
    assert s.calls == 1


async def test_the_wait_never_exceeds_the_cap():
    s = Script(*[CONNECT] * 5, "ok")
    await retry_call(s, retries=5, delay=100, idempotent=True, sleep=s.sleep)
    assert max(s.slept) == 120


async def test_an_upload_that_never_reached_the_tracker_is_repeated_without_checking():
    s = Script(CONNECT, TrackerUnavailable(503, "maintenance"), "done")
    verified = []

    async def verify():
        verified.append(1)

    assert await retry_call(s, retries=3, delay=1, idempotent=False, verify=verify, sleep=s.sleep) == "done"
    assert s.calls == 3 and verified == []


async def test_an_ambiguous_upload_failure_is_repeated_only_after_checking_it_is_not_there():
    s = Script(READ, "done")

    async def verify():
        return None                                    # not on the tracker

    assert await retry_call(s, retries=2, delay=1, idempotent=False, verify=verify, sleep=s.sleep) == "done"
    assert s.calls == 2


async def test_an_ambiguous_upload_failure_that_actually_went_through_is_not_uploaded_twice():
    s = Script(TrackerUnavailable(504, "gateway"))

    async def verify():
        return "already there"

    assert await retry_call(s, retries=2, delay=1, idempotent=False, verify=verify, sleep=s.sleep) == "already there"
    assert s.calls == 1 and s.slept == []


async def test_if_the_check_itself_fails_the_original_error_wins_and_nothing_is_repeated():
    s = Script(READ)

    async def verify():
        raise httpx.ConnectError("also down")

    with pytest.raises(httpx.ReadTimeout):
        await retry_call(s, retries=2, delay=1, idempotent=False, verify=verify, sleep=s.sleep)
    assert s.calls == 1


async def test_an_ambiguous_upload_failure_without_a_way_to_check_is_not_repeated():
    s = Script(READ)
    with pytest.raises(httpx.ReadTimeout):
        await retry_call(s, retries=2, delay=1, idempotent=False, sleep=s.sleep)
    assert s.calls == 1


# ---- the tracker raises instead of returning for statuses that pass ----------------------------------------------

CFG = Unit3dConfig(name="T", base_url="https://t.example", api_key="k", announce_url="https://t.example/a/pk",
                   category_ids={"movie": 1}, type_ids={"WEB-DL": 4}, resolution_ids={"1080p": 3})


def _release(tmp_path) -> Release:
    video = tmp_path / "Movie.2020.1080p.WEB-DL-GRP.mkv"
    video.write_bytes(b"x" * 2048)
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="Movie", year=2020, resolution="1080p", source="WEB-DL", tmdb_id=42)
    return Release(path=video, meta=meta, name="Movie.2020.1080p.WEB-DL-GRP")


@pytest.mark.parametrize("code", [429, 500, 502, 503, 504])
@respx.mock
async def test_unit3d_reports_a_passing_status_as_unavailable_with_the_trackers_words(tmp_path, code):
    torrent = tmp_path / "x.torrent"
    torrent.write_bytes(b"d4:infod4:name1:xee")
    respx.post("https://t.example/api/torrents/upload").mock(return_value=httpx.Response(code, json={"message": "try later"}))
    release = _release(tmp_path).model_copy(update={"torrent_path": torrent})
    with pytest.raises(TrackerUnavailable) as caught:
        await Unit3dTracker(CFG).upload(release)
    assert str(caught.value) == f"HTTP {code}: try later"


@respx.mock
async def test_unit3d_keeps_returning_an_ordinary_refusal(tmp_path):
    torrent = tmp_path / "x.torrent"
    torrent.write_bytes(b"d4:infod4:name1:xee")
    respx.post("https://t.example/api/torrents/upload").mock(return_value=httpx.Response(422, json={"success": False, "message": "bad name"}))
    result = await Unit3dTracker(CFG).upload(_release(tmp_path).model_copy(update={"torrent_path": torrent}))
    assert not result.ok and "bad name" in result.error


# ---- the pipeline ------------------------------------------------------------------------------------------------

class FakeTracker(Tracker):
    name = "FAKE"

    def __init__(self, dupes, uploads):
        self.dupes, self.uploads, self.upload_calls, self.dupe_calls = list(dupes), list(uploads), 0, 0

    def announce_url(self): return "https://t.example/announce/pk"
    def source_tag(self): return "FAKE"

    async def find_duplicate(self, release):
        self.dupe_calls += 1
        outcome = self.dupes.pop(0) if len(self.dupes) > 1 else self.dupes[0]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    async def upload(self, release, *, anonymous=False):
        self.upload_calls += 1
        outcome = self.uploads.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def _pipeline(tmp_path, retries=2):
    log, waited = [], []

    async def sleep(seconds):
        waited.append(seconds)

    pipeline = UploadPipeline(work_dir=tmp_path / "work", retries=retries, retry_delay=7, sleep=sleep,
                              progress=lambda stage, msg: log.append((stage, msg)))
    return pipeline, log, waited


OK = TrackerResult(tracker="FAKE", ok=True, url="https://t.example/t/1")


async def test_a_brief_outage_during_the_upload_is_ridden_out(tmp_path):
    tracker = FakeTracker([None], [httpx.ConnectError("refused"), TrackerUnavailable(503, "maintenance"), OK])
    pipeline, log, waited = _pipeline(tmp_path)
    [result] = await pipeline.publish(_release(tmp_path), [tracker])
    assert result.ok and tracker.upload_calls == 3 and waited == [7, 14]
    assert [m for s, m in log if s == "retry"][0].startswith("FAKE: la subida falló (ConnectError). Reintento 1/2 en 7 s")


async def test_the_duplicate_check_is_retried_too(tmp_path):
    tracker = FakeTracker([httpx.ReadTimeout("slow"), _status_error(502), None], [OK])
    pipeline, _, waited = _pipeline(tmp_path)
    [result] = await pipeline.publish(_release(tmp_path), [tracker])
    assert result.ok and tracker.dupe_calls == 3 and waited == [7, 14]


async def test_when_the_answer_was_lost_but_the_upload_went_through_it_is_not_repeated(tmp_path):
    # first check (before uploading): not there; the upload times out; the re-check finds it
    tracker = FakeTracker([None, "https://t.example/t/77"], [httpx.ReadTimeout("slow")])
    pipeline, log, waited = _pipeline(tmp_path)
    [result] = await pipeline.publish(_release(tmp_path), [tracker])
    assert result.ok and result.url == "https://t.example/t/77" and tracker.upload_calls == 1 and waited == []
    assert any("ya está en el tracker" in m for _, m in log)


async def test_a_500_is_repeated_only_when_the_tracker_does_not_have_the_release(tmp_path):
    tracker = FakeTracker([None], [TrackerUnavailable(500, "boom"), OK])
    pipeline, _, waited = _pipeline(tmp_path)
    [result] = await pipeline.publish(_release(tmp_path), [tracker])
    assert result.ok and tracker.upload_calls == 2 and waited == [7]


async def test_running_out_of_retries_reports_the_trackers_own_message(tmp_path):
    tracker = FakeTracker([None], [TrackerUnavailable(503, "maintenance")] * 3)
    pipeline, _, waited = _pipeline(tmp_path)
    [result] = await pipeline.publish(_release(tmp_path), [tracker])
    assert not result.ok and result.error == "HTTP 503: maintenance" and tracker.upload_calls == 3 and waited == [7, 14]


async def test_cancelling_while_waiting_to_retry_stops_the_publication(tmp_path):
    from app.uploader.retry import Cancelled

    tracker = FakeTracker([None], [TrackerUnavailable(503, "maintenance"), OK])
    pipeline, _, _ = _pipeline(tmp_path)

    async def cancelled_sleep(seconds):
        raise Cancelled

    pipeline._sleep = cancelled_sleep
    [result] = await pipeline.publish(_release(tmp_path), [tracker])
    assert pipeline.cancelled and not result.ok and tracker.upload_calls == 1


async def test_with_retries_off_nothing_is_repeated(tmp_path):
    tracker = FakeTracker([None], [TrackerUnavailable(503, "maintenance")])
    pipeline, _, waited = _pipeline(tmp_path, retries=0)
    [result] = await pipeline.publish(_release(tmp_path), [tracker])
    assert not result.ok and tracker.upload_calls == 1 and waited == []


async def test_a_refusal_is_final(tmp_path):
    tracker = FakeTracker([None], [TrackerResult(tracker="FAKE", ok=False, error="HTTP 422: bad name")])
    pipeline, _, waited = _pipeline(tmp_path)
    [result] = await pipeline.publish(_release(tmp_path), [tracker])
    assert result.error == "HTTP 422: bad name" and tracker.upload_calls == 1 and waited == []


# ---- settings ----------------------------------------------------------------------------------------------------

def test_the_retry_settings_have_safe_defaults_and_limits(client, admin_headers):
    view = client.get("/api/settings", headers=admin_headers).json()
    assert (view["tracker_retries"], view["tracker_retry_delay"]) == (2, 15)
    saved = client.put("/api/settings/general", headers=admin_headers, json={"tracker_retries": 4, "tracker_retry_delay": 30}).json()
    assert (saved["tracker_retries"], saved["tracker_retry_delay"]) == (4, 30)
    for bad in ({"tracker_retries": 6}, {"tracker_retries": -1}, {"tracker_retry_delay": 0}, {"tracker_retry_delay": 500}):
        assert client.put("/api/settings/general", headers=admin_headers, json=bad).status_code == 422
