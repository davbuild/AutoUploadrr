import shutil
import subprocess
from datetime import date, timedelta

import httpx
import pytest
import respx

from app.uploader.naming import episode_map
from app.uploader.packs import pack_warnings, ranges
from app.uploader.pipeline import UploadPipeline
from app.uploader.tmdb import TmdbClient

# ---- formatting ranges ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("numbers, text", [
    ([], ""), ([3], "3"), ([1, 2, 3], "1–3"), ([1, 2, 3, 5, 7, 8], "1–3, 5, 7–8"), ([8, 7, 5, 5, 1], "1, 5, 7–8"),
    (list(range(1, 60, 2)), "1, 3, 5, 7, 9, 11, 13, 15, 17, 19, 21, 23…"),
])
def test_ranges(numbers, text):
    assert ranges(numbers) == text


# ---- reading the files --------------------------------------------------------------------------------------------

def test_episodes_are_grouped_by_season_including_double_episode_files():
    names = ["Show.S01E01.mkv", "Show.S01E02E03.mkv", "Show.S01E05.mkv", "Show.S02E01.mkv", "Movie.2020.1080p.mkv", "Show.S01E01.nfo"]
    assert episode_map(names) == {1: [1, 2, 3, 5], 2: [1]}


def test_names_without_a_clear_season_are_left_out():
    assert episode_map(["Show.E05.mkv", "random.mkv"]) == {}


# ---- the warnings -------------------------------------------------------------------------------------------------

def test_a_complete_run_has_no_warnings():
    assert pack_warnings({1: [1, 2, 3, 4]}) == []
    assert pack_warnings({1: [1, 2, 3, 4]}, {1: 4}) == []


def test_holes_inside_the_run_are_reported_without_tmdb():
    assert pack_warnings({1: [1, 2, 4, 5, 8]}) == ["Faltan episodios en la temporada 1: 3, 6–7."]


def test_a_pack_that_starts_late_is_questioned_without_tmdb():
    assert pack_warnings({2: [3, 4, 5]}) == ["La temporada 2 empieza en el episodio 3: ¿faltan los anteriores?"]


def test_with_tmdb_the_start_and_the_end_are_checked_too():
    out = pack_warnings({1: [3, 4, 5]}, {1: 8})
    assert out == ["Faltan episodios en la temporada 1: 1–2, 6–8 (hay 3 de 8 emitidos según TMDb)."]


def test_extra_episodes_beyond_what_aired_are_flagged():
    out = pack_warnings({1: [1, 2, 3, 4, 5]}, {1: 3})
    assert out == ["Sobran episodios en la temporada 1: TMDb solo tiene 3 emitidos y el pack llega al 5."]


def test_each_season_is_judged_on_its_own():
    out = pack_warnings({1: [1, 2, 3], 2: [1, 3]}, {1: 3, 2: 4})
    assert out == ["Faltan episodios en la temporada 2: 2, 4 (hay 2 de 4 emitidos según TMDb)."]


def test_unknown_air_counts_fall_back_to_the_files_alone():
    assert pack_warnings({1: [1, 3]}, {1: None}) == ["Faltan episodios en la temporada 1: 2."]
    assert pack_warnings({}, {}) == []


# ---- what TMDb says has aired -------------------------------------------------------------------------------------

def _season(*dates):
    return {"episodes": [{"episode_number": i + 1, "air_date": d} for i, d in enumerate(dates)]}


@respx.mock
async def test_only_aired_episodes_count():
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    respx.get("https://api.themoviedb.org/3/tv/9/season/1").mock(return_value=httpx.Response(200, json=_season("2020-01-01", "2020-01-08", tomorrow, None)))
    client = TmdbClient("a" * 32)
    assert await client.aired_episodes(9, 1) == 2
    assert await client.aired_episodes(9, 1, today="2020-01-01") == 1
    await client.aclose()


@respx.mock
async def test_unknown_when_tmdb_has_no_dates_or_errors():
    respx.get("https://api.themoviedb.org/3/tv/9/season/1").mock(return_value=httpx.Response(200, json=_season(None, None)))
    respx.get("https://api.themoviedb.org/3/tv/9/season/2").mock(return_value=httpx.Response(404))
    respx.get("https://api.themoviedb.org/3/tv/9/season/3").mock(return_value=httpx.Response(500))
    client = TmdbClient("a" * 32)
    assert [await client.aired_episodes(9, n) for n in (1, 2, 3)] == [None, None, None]
    await client.aclose()


# ---- end to end on real files -------------------------------------------------------------------------------------

def _pack(tmp_path, numbers):
    pack = tmp_path / "Show Name"
    pack.mkdir(parents=True)
    for number in numbers:
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=1:size=160x120:rate=10", "-pix_fmt", "yuv420p",
                        str(pack / f"Show.Name.S01E{number:02d}.720p.WEB-DL.H.264-GRP.mkv")], check=True, capture_output=True)
    return pack


needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg needed for the sample videos")


@needs_ffmpeg
async def test_a_pack_with_a_hole_gets_a_warning_in_the_release_and_the_log(tmp_path):
    log = []
    pipeline = UploadPipeline(work_dir=tmp_path / "work", progress=lambda stage, msg: log.append(msg))
    release = await pipeline.prepare(_pack(tmp_path, [1, 2, 4]))
    assert release.warnings == ["Faltan episodios en la temporada 1: 3."]
    assert any(m == "Aviso: Faltan episodios en la temporada 1: 3." for m in log)


@needs_ffmpeg
async def test_a_complete_pack_and_single_episodes_have_no_warnings(tmp_path):
    pipeline = UploadPipeline(work_dir=tmp_path / "work")
    assert (await pipeline.prepare(_pack(tmp_path, [1, 2, 3]))).warnings == []
    single = tmp_path / "Show.Name.S01E02.720p.WEB-DL.H.264-GRP.mkv"
    shutil.copy(next((tmp_path / "Show Name").iterdir()), single)
    assert (await pipeline.prepare(single)).warnings == []


@needs_ffmpeg
@respx.mock
async def test_with_tmdb_a_short_pack_is_compared_with_what_aired(tmp_path):
    respx.get("https://api.themoviedb.org/3/search/movie").mock(return_value=httpx.Response(200, json={"results": []}))   # "Show Name" is tried as a film first
    respx.get("https://api.themoviedb.org/3/search/tv").mock(return_value=httpx.Response(200, json={"results": [{"id": 9}]}))
    respx.get("https://api.themoviedb.org/3/tv/9").mock(return_value=httpx.Response(200, json={"name": "Show Name", "first_air_date": "2020-01-01", "external_ids": {}}))
    respx.get("https://api.themoviedb.org/3/tv/9/season/1").mock(return_value=httpx.Response(200, json=_season(*["2020-01-01"] * 5)))
    pipeline = UploadPipeline(work_dir=tmp_path / "work", tmdb=TmdbClient("a" * 32))
    release = await pipeline.prepare(_pack(tmp_path, [1, 2, 3]))
    await pipeline.aclose()
    assert release.warnings == ["Faltan episodios en la temporada 1: 4–5 (hay 3 de 5 emitidos según TMDb)."]


# ---- the job stops for review --------------------------------------------------------------------------------------

@needs_ffmpeg
def test_a_job_with_review_off_still_waits_when_the_pack_has_gaps(client, admin_headers, monkeypatch):
    import time

    from app.config import get_settings

    client.post("/api/settings/import", headers=admin_headers, json={"content": "config = {'TRACKERS': {'T': {'announce_url': 'https://t.example/a/pk', 'api_key': 'k'}}}"})
    pack = _pack(get_settings().upload_root, [1, 3])
    out = client.post("/api/jobs", headers=admin_headers, json={"source": str(pack), "trackers": ["T"], "dry_run": True, "review": False})
    assert out.status_code == 201, out.text
    status, body = "", {}
    for _ in range(80):
        body = client.get(f"/api/jobs/{out.json()['id']}", headers=admin_headers).json()
        status = body["status"]
        if status in {"awaiting_review", "done", "failed"}:
            break
        time.sleep(0.5)
    assert status == "awaiting_review"
    assert body["release"]["warnings"] == ["Faltan episodios en la temporada 1: 2."]
    events = " ".join(e["message"] for e in client.get(f"/api/jobs/{out.json()['id']}/events", headers=admin_headers).json())
    assert "hay avisos sobre el release" in events
