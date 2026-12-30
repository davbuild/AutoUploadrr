import httpx
import respx

from app import jobs
from tests.test_arr import RADARR, SONARR, _save

CONFIG = "config = {'TRACKERS': {'EMU': {'announce_url': 'https://emu.example/a/PASSKEY', 'api_key': 'tracker-secret'}}}"


def _setup(client, headers):
    client.post("/api/settings/import", headers=headers, json={"content": CONFIG})
    _save(client, headers, radarr={"url": RADARR, "api_key": "K", "quality_profile_id": 4}, sonarr={"url": SONARR, "api_key": "K", "quality_profile_id": 4})


def _uploaded(owner, tmdb_id, kind="movie", season=None, ok=True):
    job_id = jobs.new_job(created_by=owner, source="/m/x.mkv", trackers=["EMU"])
    jobs.update_job(job_id, release={"name": "Dune.2021.1080p", "meta": {"kind": kind, "tmdb_id": tmdb_id, "title": "Dune", "season": season}},
                    results=[{"tracker": "EMU", "ok": ok, "url": "https://emu.example/torrents/5"}])
    return job_id


def test_the_overview_counts_only_successful_uploads(client, admin_headers):
    _setup(client, admin_headers)
    _uploaded(1, 438631)
    _uploaded(1, 1, ok=False)
    assert client.get("/api/tracker-library", headers=admin_headers).json() == [{"name": "EMU", "uploads": 1, "games": False}]
    got = client.get("/api/tracker-library/EMU/uploads", headers=admin_headers).json()
    assert len(got) == 1 and got[0]["tmdb_id"] == 438631 and got[0]["url"].endswith("/5")
    assert client.get("/api/tracker-library/NOPE/uploads", headers=admin_headers).status_code == 404


@respx.mock
def test_radarr_movies_with_a_file_are_marked_when_already_uploaded(client, admin_headers):
    _setup(client, admin_headers)
    _uploaded(1, 438631)
    respx.get(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(200, json=[
        {"id": 1, "title": "Dune", "year": 2021, "tmdbId": 438631, "hasFile": True, "movieFile": {"path": "/movies/Dune (2021)/Dune.mkv"}},
        {"id": 2, "title": "Heat", "year": 1995, "tmdbId": 949, "hasFile": True, "movieFile": {"path": "/movies/Heat (1995)/Heat.mkv"}},
        {"id": 3, "title": "Wanted", "year": 2030, "tmdbId": 7, "hasFile": False}]))
    rows = client.get("/api/tracker-library/EMU/library", params={"source": "radarr"}, headers=admin_headers).json()
    assert [r["title"] for r in rows] == ["Dune", "Heat"]
    assert rows[0]["uploaded"]["job_id"] and rows[1]["uploaded"] is None
    assert rows[1]["path"] == "/movies/Heat (1995)/Heat.mkv"


@respx.mock
def test_sonarr_gives_one_row_per_season_with_files_and_their_folder(client, admin_headers):
    _setup(client, admin_headers)
    _uploaded(1, 100, kind="tv", season=1)
    respx.get(f"{SONARR}/api/v3/series").mock(return_value=httpx.Response(200, json=[
        {"id": 5, "title": "Show", "year": 2020, "tmdbId": 100, "seasons": [{"seasonNumber": 1, "statistics": {"episodeCount": 3}}, {"seasonNumber": 2, "statistics": {"episodeCount": 8}}]}]))
    respx.get(f"{SONARR}/api/v3/episodefile").mock(return_value=httpx.Response(200, json=[
        {"seasonNumber": 1, "path": "/tv/Show/Season 1/a.mkv"}, {"seasonNumber": 1, "path": "/tv/Show/Season 1/b.mkv"},
        {"seasonNumber": 2, "path": "/tv/Show/Season 2/a.mkv"}]))
    rows = client.get("/api/tracker-library/EMU/library", params={"source": "sonarr"}, headers=admin_headers).json()
    assert [(r["season"], r["path"], r["episodes"]) for r in rows] == [
        (1, "/tv/Show/Season 1", {"have": 2, "total": 3}), (2, "/tv/Show/Season 2", {"have": 1, "total": 8})]
    assert rows[0]["uploaded"] is not None and rows[1]["uploaded"] is None


def test_the_library_needs_the_program_configured(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    assert client.get("/api/tracker-library/EMU/library", params={"source": "radarr"}, headers=admin_headers).status_code == 409


def _item(name, tmdb, **extra):
    attrs = {"name": name, "size": 1, "resolution": "1080p", "type": "WEB-DL", "category": "Movie", "tmdb_id": tmdb, "season_number": None, "episode_number": None,
             "details_link": "https://emu.example/torrents/9", "created_at": "2026-01-02T03:04:05Z"}
    attrs.update(extra)
    return {"attributes": attrs}


def test_without_a_username_the_tracker_is_not_asked(client, admin_headers):
    _setup(client, admin_headers)
    assert client.get("/api/tracker-library/EMU/mine", headers=admin_headers).json() == {"configured": False, "items": [], "error": None}


@respx.mock
def test_what_the_account_uploaded_by_hand_is_listed_from_the_tracker(client, admin_headers):
    _setup(client, admin_headers)
    detail = client.get("/api/settings/trackers/EMU", headers=admin_headers).json()
    assert detail["username"] == ""
    saved = client.put("/api/settings/trackers/EMU", headers=admin_headers, json={"base_url": detail["base_url"], "username": "alice"})
    assert saved.status_code == 200, saved.text
    route = respx.get("https://emu.example/api/torrents/filter").mock(return_value=httpx.Response(200, json={"data": [
        _item("Dune.2021", 438631), _item("Show.S02", 100, category="TV", season_number=2)]}))
    out = client.get("/api/tracker-library/EMU/mine", headers=admin_headers).json()
    assert route.calls.last.request.url.params["uploader"] == "alice"
    assert out["configured"] and out["error"] is None
    assert [(i["name"], i["kind"], i["tmdb_id"], i["season"]) for i in out["items"]] == [("Dune.2021", "movie", 438631, None), ("Show.S02", "tv", 100, 2)]


@respx.mock
def test_a_tracker_that_refuses_is_reported_not_raised(client, admin_headers):
    _setup(client, admin_headers)
    client.put("/api/settings/trackers/EMU", headers=admin_headers, json={"base_url": "https://emu.example", "username": "alice"})
    respx.get("https://emu.example/api/torrents/filter").mock(return_value=httpx.Response(401))
    assert client.get("/api/tracker-library/EMU/mine", headers=admin_headers).json()["error"] == "La API key fue rechazada"


@respx.mock
def test_the_open_requests_are_listed_from_the_tracker(client, admin_headers):
    _setup(client, admin_headers)
    route = respx.get("https://emu.example/api/requests/filter").mock(return_value=httpx.Response(200, json={"data": [
        {"id": 7, "name": "Show S04", "category_id": 2, "tmdb": 100, "season_number": 4, "episode_number": 0, "bounty": 500, "claimed": True, "created": "2026-01-02T03:04:05Z"},
        {"id": 8, "name": "Dune", "category_id": 1, "tmdb": 438631, "season_number": None, "bounty": 0, "claimed": False, "created": None, "description": " 4K please "}]}))
    out = client.get("/api/tracker-library/EMU/requests", headers=admin_headers).json()
    assert route.calls.last.request.url.params["filled"] == "0"
    assert out["error"] is None
    assert [(i["name"], i["kind"], i["season"], i["bounty"], i["claimed"]) for i in out["items"]] == [("Show S04", "tv", 4, 500, True), ("Dune", "movie", None, 0, False)]
    assert out["items"][0]["link"] == "https://emu.example/requests/7"
    assert [i["comment"] for i in out["items"]] == ["", "4K please"]


@respx.mock
def test_a_tracker_without_requests_api_is_reported_not_raised(client, admin_headers):
    _setup(client, admin_headers)
    respx.get("https://emu.example/api/requests/filter").mock(return_value=httpx.Response(404))
    assert client.get("/api/tracker-library/EMU/requests", headers=admin_headers).json()["error"] == "El tracker respondió HTTP 404"


@respx.mock
def test_requests_with_text_numbers_and_wrapped_attributes_do_not_break(client, admin_headers):
    _setup(client, admin_headers)
    respx.get("https://emu.example/api/requests/filter").mock(return_value=httpx.Response(200, json={"data": [
        {"id": 3, "attributes": {"name": "Wrapped", "category_id": "2", "tmdb": "100", "season_number": "2", "bounty": "125000.00", "claimed": 0, "created_at": "2026-01-01"}}]}))
    out = client.get("/api/tracker-library/EMU/requests", headers=admin_headers).json()
    assert out["error"] is None
    assert [(i["name"], i["kind"], i["tmdb_id"], i["season"], i["bounty"]) for i in out["items"]] == [("Wrapped", "tv", 100, 2, 125000)]


@respx.mock
def test_a_reply_that_is_not_json_is_reported_not_raised(client, admin_headers):
    _setup(client, admin_headers)
    respx.get("https://emu.example/api/requests/filter").mock(return_value=httpx.Response(200, text="<html>"))
    assert client.get("/api/tracker-library/EMU/requests", headers=admin_headers).json()["error"]
