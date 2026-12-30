import shutil
import subprocess
import time

import httpx
import pytest
import respx

from app.uploader.models import MediaKind, MediaMetadata
from app.uploader.naming import clean_title, parse_filename, title_candidates
from app.uploader.tmdb import TmdbClient, TmdbNotFound
from tests.test_api import CONFIG_TEXT

KEY = "0123456789abcdef0123456789abcdef"


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Big Buck Bunny ｜ Película Completa", "Big Buck Bunny"),          # fullwidth bar from YouTube
        ("Película Completa | Big Buck Bunny", "Big Buck Bunny"),           # noise first
        ("Some Movie - Full Movie HD", "Some Movie"),
        ("Star Wars: A New Hope", "Star Wars: A New Hope"),                  # real subtitle is kept
        ("Movie (2010) [Latino]", "Movie (2010)"),                            # year kept, tag dropped
        ("Película Completa", "Película Completa"),                           # nothing left: fall back to the input
        ("La Pelicula de Ana", "La Pelicula de Ana"),                        # the same words in a real title stay
        ("Pelicula de Prueba", "Pelicula de Prueba"),
        ("Free Guy", "Free Guy"),
        ("Official Secrets", "Official Secrets"),
        ("Big Buck Bunny Película Completa en español latino", "Big Buck Bunny"),
    ],
)
def test_clean_title(raw, expected):
    assert clean_title(raw) == expected


def test_a_release_name_keeps_the_words_of_its_title():
    assert parse_filename("La.Pelicula.de.Ana.2024.1080p.WEB-DL.mkv").title == "La Pelicula de Ana"


def test_title_candidates_add_subtitle_free_variant():
    assert title_candidates("Star Wars: A New Hope") == ["Star Wars: A New Hope", "Star Wars"]


def test_parse_filename_of_a_youtube_title():
    meta = parse_filename("Big Buck Bunny ｜ Película Completa.mkv")
    assert meta.title == "Big Buck Bunny"


def _details(title):
    return httpx.Response(
        200,
        json={"title": title, "release_date": "2008-04-10", "overview": "o",
              "external_ids": {"imdb_id": "tt1254207"}},
    )


@respx.mock
async def test_falls_back_to_a_cleaner_query_and_the_other_kind():
    def search(request):
        # only the cleaned movie query without a year matches
        if (request.url.path.endswith("/search/movie") and request.url.params["query"] == "Big Buck Bunny"
                and "year" not in request.url.params):
            return httpx.Response(200, json={"results": [{"id": 10378}]})
        return httpx.Response(200, json={"results": []})

    respx.get(url__regex=r".*/search/(movie|tv)").mock(side_effect=search)
    respx.get("https://api.themoviedb.org/3/movie/10378").mock(return_value=_details("Big Buck Bunny"))
    meta = MediaMetadata(kind=MediaKind.TV, title="Big Buck Bunny ｜ Película Completa", year=1999)
    out = await TmdbClient(KEY).enrich(meta)
    assert out.tmdb_id == 10378 and out.kind is MediaKind.MOVIE and out.title == "Big Buck Bunny"


@respx.mock
async def test_no_match_raises_not_found():
    respx.get(url__regex=r".*/search/(movie|tv)").mock(return_value=httpx.Response(200, json={"results": []}))
    with pytest.raises(TmdbNotFound):
        await TmdbClient(KEY).enrich(MediaMetadata(kind=MediaKind.MOVIE, title="Zzzzzz"))


@respx.mock
async def test_by_id_and_unknown_id():
    respx.get("https://api.themoviedb.org/3/movie/10378").mock(return_value=_details("Big Buck Bunny"))
    respx.get("https://api.themoviedb.org/3/movie/1").mock(return_value=httpx.Response(404))
    base = MediaMetadata(kind=MediaKind.MOVIE, title="junk", resolution="1080p")
    out = await TmdbClient(KEY).by_id(base, MediaKind.MOVIE, 10378)
    assert out.title == "Big Buck Bunny" and out.resolution == "1080p" and out.imdb_id == 1254207
    with pytest.raises(TmdbNotFound):
        await TmdbClient(KEY).by_id(base, MediaKind.MOVIE, 1)


CONFIG_WITH_TMDB = CONFIG_TEXT.replace("'tmdb_api': 'TMDB_API'", f"'tmdb_api': '{KEY}'")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg needed for the sample video")
@respx.mock(assert_all_called=False)
def test_unmatched_job_stops_for_review_even_when_review_is_off(respx_mock, client, admin_headers, tmp_path):
    respx_mock.route(host="127.0.0.1").pass_through()
    respx_mock.get(url__regex=r".*/search/(movie|tv)").mock(return_value=httpx.Response(200, json={"results": []}))
    respx_mock.get("https://api.themoviedb.org/3/movie/10378").mock(return_value=_details("Big Buck Bunny"))
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG_WITH_TMDB})

    media = tmp_path / "data" / "media"
    media.mkdir(parents=True, exist_ok=True)
    video = media / "Big Buck Bunny ｜ Película Completa.mkv"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=10", str(video)],
        check=True, capture_output=True,
    )
    job = client.post(
        "/api/jobs", headers=admin_headers,
        json={"source": str(video), "trackers": ["FAKE"], "dry_run": True, "review": False},
    ).json()

    state = {}
    for _ in range(60):
        state = client.get(f"/api/jobs/{job['id']}", headers=admin_headers).json()
        if state["status"] in {"awaiting_review", "failed", "done"}:
            break
        time.sleep(0.5)
    events = client.get(f"/api/jobs/{job['id']}/events", headers=admin_headers).json()
    assert state["status"] == "awaiting_review", (state["error"], [e["message"] for e in events])
    assert any(e["level"] == "warn" and "Sin coincidencia en TMDb" in e["message"] for e in events)
    assert state["release"]["meta"]["tmdb_id"] is None

    # fix it by hand
    fixed = client.post(f"/api/jobs/{job['id']}/tmdb", headers=admin_headers, json={"tmdb_id": 10378, "kind": "movie"})
    assert fixed.status_code == 200, fixed.text
    meta = fixed.json()["release"]["meta"]
    assert meta["tmdb_id"] == 10378 and meta["title"] == "Big Buck Bunny"

    # unknown ids give a clear 404
    respx_mock.get("https://api.themoviedb.org/3/movie/1").mock(return_value=httpx.Response(404))
    bad = client.post(f"/api/jobs/{job['id']}/tmdb", headers=admin_headers, json={"tmdb_id": 1, "kind": "movie"})
    assert bad.status_code == 404


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg needed for the sample video")
@respx.mock(assert_all_called=False)
def test_tmdb_chosen_when_creating_the_job_is_used_instead_of_searching(respx_mock, client, admin_headers, tmp_path):
    respx_mock.route(host="127.0.0.1").pass_through()
    search = respx_mock.get(url__regex=r".*/search/(movie|tv)").mock(return_value=httpx.Response(200, json={"results": []}))
    respx_mock.get("https://api.themoviedb.org/3/movie/10378").mock(return_value=_details("Big Buck Bunny"))
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG_WITH_TMDB})

    media = tmp_path / "data" / "media"
    media.mkdir(parents=True, exist_ok=True)
    video = media / "Big Buck Bunny ｜ Película Completa.mkv"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=10", str(video)],
        check=True, capture_output=True,
    )
    job = client.post(
        "/api/jobs", headers=admin_headers,
        json={"source": str(video), "trackers": ["FAKE"], "dry_run": True, "review": True, "tmdb": {"tmdb_id": 10378, "kind": "movie"}},
    ).json()
    assert job["tmdb_pick"] == {"tmdb_id": 10378, "kind": "movie"}

    state = {}
    for _ in range(60):
        state = client.get(f"/api/jobs/{job['id']}", headers=admin_headers).json()
        if state["status"] in {"awaiting_review", "failed", "done"}:
            break
        time.sleep(0.5)
    assert state["status"] == "awaiting_review", state["error"]
    assert state["release"]["meta"]["tmdb_id"] == 10378 and state["release"]["meta"]["title"] == "Big Buck Bunny"
    assert not search.called                      # nothing was guessed from the file name


def test_job_creation_rejects_a_bad_tmdb_choice(client, admin_headers):
    bad = client.post("/api/jobs", headers=admin_headers, json={"source": "/x.mkv", "tmdb": {"tmdb_id": 0, "kind": "movie"}})
    assert bad.status_code == 422


def test_set_tmdb_validates_input(client, admin_headers):
    resp = client.post("/api/jobs/999/tmdb", headers=admin_headers, json={"tmdb_id": 1, "kind": "movie"})
    assert resp.status_code == 404
    bad = client.post("/api/jobs/999/tmdb", headers=admin_headers, json={"tmdb_id": 0, "kind": "movie"})
    assert bad.status_code == 422
