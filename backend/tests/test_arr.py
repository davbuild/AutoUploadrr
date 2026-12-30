import json

import httpx
import pytest
import respx

from app import jobs
from app.arr import ArrClient, ArrConfig, ArrError, folder_of, to_their_path
from app.pathmaps import PathMap
from tests.test_tmdb_search import _configure_tmdb

RADARR = "http://radarr.lan:7878"
SONARR = "http://sonarr.lan:8989"


_REAL_TAG_IDS = ArrClient._tag_ids
_REAL_SET_GROUP = ArrClient._set_group


def _cfg(url=RADARR, **kw):
    return ArrConfig(url=url, api_key="SECRET-KEY", quality_profile_id=4, **kw)


# ---- the config and the paths ------------------------------------------------------------------------------------

@pytest.mark.parametrize("url", ["radarr.lan:7878", "ftp://x", "http://user:pass@x:1", "javascript:alert(1)", ""])
def test_the_address_must_be_a_plain_http_url(url):
    with pytest.raises(ValueError):
        ArrConfig(url=url)


def test_a_trailing_slash_is_dropped_and_ready_needs_key_and_profile():
    assert ArrConfig(url="http://x:1/").url == "http://x:1"
    assert not ArrConfig(url="http://x:1", api_key="k").ready and _cfg().ready


def test_paths_are_left_alone_when_every_program_sees_the_same_folders():
    assert to_their_path("/media/movies/Dune (2021)", []) == "/media/movies/Dune (2021)"
    assert to_their_path("C:\\media\\x", []) == "C:/media/x"


def test_path_maps_written_for_the_webhook_work_backwards_here():
    maps = [PathMap(source="/data/movies", target="/media/movies"), PathMap(source="/data/tv", target="/media/tv")]
    assert to_their_path("/media/movies/Dune (2021)", maps) == "/data/movies/Dune (2021)"
    assert to_their_path("/media/tv/Show", maps) == "/data/tv/Show"
    assert to_their_path("/media/moviesX/Odd", maps) == "/media/moviesX/Odd"                  # whole components only


def test_the_folder_to_look_at_is_the_folder_itself_or_the_one_holding_a_file():
    assert folder_of("/media/tv/Show.S01/", True) == "/media/tv/Show.S01"
    assert folder_of("/media/movies/Dune.2021.mkv", False) == "/media/movies"


# ---- Radarr: registered where the files already are, never searching ---------------------------------------------------

@respx.mock
async def test_a_movie_is_added_unmonitored_pointing_at_its_folder_and_rescanned_without_any_search():
    respx.get(f"{RADARR}/api/v3/movie", params={"tmdbId": "603"}).mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{RADARR}/api/v3/movie/lookup", params={"term": "tmdb:603"}).mock(
        return_value=httpx.Response(200, json=[{"title": "The Matrix", "tmdbId": 603, "year": 1999, "images": []}]))
    post = respx.post(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(201, json={"id": 9}))
    command = respx.post(f"{RADARR}/api/v3/command").mock(return_value=httpx.Response(201, json={}))
    out = await ArrClient("radarr", _cfg()).add_movie(603, "/media/movies/The Matrix (1999)")
    assert out == {"status": "added", "title": "The Matrix", "link": f"{RADARR}/movie/603", "id": 9, "path": "/media/movies/The Matrix (1999)", "has_file": False}
    sent = json.loads(post.calls[0].request.content)
    assert sent["path"] == "/media/movies/The Matrix (1999)" and sent["qualityProfileId"] == 4 and sent["tmdbId"] == 603
    assert sent["monitored"] is False and sent["addOptions"] == {"searchForMovie": False}          # nothing is searched or fetched
    assert post.calls[0].request.headers["x-api-key"] == "SECRET-KEY" and "rootFolderPath" not in sent
    assert json.loads(command.calls[0].request.content) == {"name": "RescanMovie", "movieIds": [9]}


@respx.mock
async def test_a_movie_already_in_radarr_is_not_touched():
    respx.get(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(200, json=[{"id": 1}]))
    post = respx.post(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(201, json={}))
    command = respx.post(f"{RADARR}/api/v3/command").mock(return_value=httpx.Response(201, json={}))
    assert (await ArrClient("radarr", _cfg()).add_movie(603, "/m"))["status"] == "exists" and not post.called and not command.called


@respx.mock
async def test_radarr_not_knowing_the_movie_or_refusing_it_is_a_clear_error():
    respx.get(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{RADARR}/api/v3/movie/lookup").mock(return_value=httpx.Response(200, json=[]))
    with pytest.raises(ArrError, match="no encuentra"):
        await ArrClient("radarr", _cfg()).add_movie(1, "/m")
    respx.get(f"{RADARR}/api/v3/movie/lookup").mock(return_value=httpx.Response(200, json=[{"title": "X", "tmdbId": 1}]))
    respx.post(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(400, json=[{"errorMessage": "Path is already configured for another movie"}]))
    with pytest.raises(ArrError, match="already configured"):
        await ArrClient("radarr", _cfg()).add_movie(1, "/m")


# ---- Sonarr -----------------------------------------------------------------------------------------------------------

@respx.mock
async def test_a_series_is_added_unmonitored_with_nothing_to_search_and_rescanned():
    respx.get(f"{SONARR}/api/v3/series", params={"tvdbId": "81189"}).mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{SONARR}/api/v3/series/lookup", params={"term": "tvdb:81189"}).mock(
        return_value=httpx.Response(200, json=[{"title": "Breaking Bad", "tvdbId": 81189, "titleSlug": "breaking-bad"}]))
    respx.get(f"{SONARR}/api/v3/languageprofile").mock(return_value=httpx.Response(200, json=[{"id": 1}]))
    post = respx.post(f"{SONARR}/api/v3/series").mock(return_value=httpx.Response(201, json={"id": 5}))
    command = respx.post(f"{SONARR}/api/v3/command").mock(return_value=httpx.Response(201, json={}))
    out = await ArrClient("sonarr", _cfg(SONARR)).add_series(81189, "/media/tv/Breaking Bad")
    assert out == {"status": "added", "title": "Breaking Bad", "link": f"{SONARR}/series/breaking-bad", "id": 5, "path": "/media/tv/Breaking Bad"}
    sent = json.loads(post.calls[0].request.content)
    assert sent["path"] == "/media/tv/Breaking Bad" and sent["monitored"] is False and sent["languageProfileId"] == 1
    assert sent["addOptions"] == {"monitor": "none", "searchForMissingEpisodes": False, "searchForCutoffUnmetEpisodes": False}
    assert json.loads(command.calls[0].request.content) == {"name": "RescanSeries", "seriesId": 5}


@respx.mock
async def test_sonarr_v4_has_no_language_profiles_and_an_existing_series_is_reported():
    respx.get(f"{SONARR}/api/v3/series", params={"tvdbId": "1"}).mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{SONARR}/api/v3/series/lookup").mock(return_value=httpx.Response(200, json=[{"title": "S", "tvdbId": 1}]))
    respx.get(f"{SONARR}/api/v3/languageprofile").mock(return_value=httpx.Response(404))
    post = respx.post(f"{SONARR}/api/v3/series").mock(return_value=httpx.Response(201, json={}))
    await ArrClient("sonarr", _cfg(SONARR)).add_series(1, "/tv/S")
    assert "languageProfileId" not in json.loads(post.calls[0].request.content)
    respx.get(f"{SONARR}/api/v3/series", params={"tvdbId": "2"}).mock(return_value=httpx.Response(200, json=[{"title": "Seen", "titleSlug": "seen"}]))
    seen = await ArrClient("sonarr", _cfg(SONARR)).add_series(2, "/tv/x")
    assert (seen["status"], seen["title"], seen["link"]) == ("exists", "Seen", f"{SONARR}/series/seen")


# ---- failures never leak the key ---------------------------------------------------------------------------------------

@respx.mock
async def test_status_profiles_and_the_messages_for_each_way_it_breaks():
    respx.get(f"{RADARR}/api/v3/system/status").mock(return_value=httpx.Response(200, json={"appName": "Radarr", "version": "5.2.0"}))
    respx.get(f"{RADARR}/api/v3/qualityprofile").mock(return_value=httpx.Response(200, json=[{"id": 4, "name": "HD-1080p"}]))
    client = ArrClient("radarr", _cfg())
    assert await client.status() == {"app": "Radarr", "version": "5.2.0"}
    assert await client.profiles() == [{"id": 4, "name": "HD-1080p"}]
    respx.get(f"{RADARR}/api/v3/system/status").mock(return_value=httpx.Response(401))
    with pytest.raises(ArrError, match="rechazó la clave"):
        await client.status()
    respx.get(f"{RADARR}/api/v3/system/status").mock(side_effect=httpx.ConnectError(f"cannot reach {RADARR}?apikey=SECRET-KEY"))
    with pytest.raises(ArrError) as err:
        await client.status()
    assert "ConnectError" in str(err.value) and "SECRET" not in str(err.value) and "radarr.lan" not in str(err.value)
    respx.get(f"{RADARR}/api/v3/system/status").mock(return_value=httpx.Response(200, text="<html>login</html>"))
    with pytest.raises(ArrError, match="no devolvió JSON"):
        await client.status()


# ---- the settings -------------------------------------------------------------------------------------------------------

def _save(client, headers, **body):
    return client.put("/api/settings/general", headers=headers, json=body)


def test_settings_keep_the_key_hidden_and_keep_it_when_left_blank(client, admin_headers):
    out = _save(client, admin_headers, radarr={"url": RADARR + "/", "api_key": "SECRET-KEY", "quality_profile_id": 4}, arr_auto_add=True)
    assert out.status_code == 200
    got = client.get("/api/settings", headers=admin_headers).json()
    assert got["radarr"] == {"url": RADARR, "api_key_set": True, "quality_profile_id": 4, "rename_before_upload": False, "root_folder": "", "move_to_library": False, "tag": "autouploadrr", "release_group": "AutoUploadrr"} and got["arr_auto_add"] is True and got["sonarr"] is None
    assert "SECRET" not in client.get("/api/settings", headers=admin_headers).text
    _save(client, admin_headers, radarr={"url": RADARR, "api_key": "", "quality_profile_id": 7})
    again = client.get("/api/settings", headers=admin_headers).json()["radarr"]
    assert again["api_key_set"] is True and again["quality_profile_id"] == 7
    assert _save(client, admin_headers, radarr={"url": "not a url"}).status_code == 422
    assert _save(client, admin_headers, clear_radarr=True, arr_auto_add=False).status_code == 200
    assert client.get("/api/settings", headers=admin_headers).json()["radarr"] is None


# ---- the endpoints ------------------------------------------------------------------------------------------------------

@respx.mock
def test_the_test_button_lists_quality_profiles_using_the_typed_or_stored_key(client, admin_headers):
    respx.get(f"{SONARR}/api/v3/system/status").mock(return_value=httpx.Response(200, json={"appName": "Sonarr", "version": "4.0"}))
    route = respx.get(f"{SONARR}/api/v3/qualityprofile").mock(return_value=httpx.Response(200, json=[{"id": 2, "name": "Any"}]))
    respx.get(f"{SONARR}/api/v3/rootfolder").mock(return_value=httpx.Response(200, json=[{"id": 1, "path": "/media/tv"}]))
    respx.get(f"{SONARR}/api/v3/config/naming").mock(return_value=httpx.Response(200, json={"renameEpisodes": False}))
    assert client.post("/api/arr/sonarr/test", headers=admin_headers, json={"url": SONARR}).status_code == 422          # no key anywhere
    out = client.post("/api/arr/sonarr/test", headers=admin_headers, json={"url": SONARR, "api_key": "typed-key"})
    assert out.status_code == 200 and out.json() == {"app": "Sonarr", "version": "4.0", "profiles": [{"id": 2, "name": "Any"}], "root_folders": ["/media/tv"],
                          "folders_visible": {"/media/tv": False}, "naming_enabled": False}
    assert route.calls[0].request.headers["x-api-key"] == "typed-key"
    _save(client, admin_headers, sonarr={"url": SONARR, "api_key": "stored-key", "quality_profile_id": 2})
    assert client.post("/api/arr/sonarr/test", headers=admin_headers, json={}).status_code == 200
    assert route.calls[-1].request.headers["x-api-key"] == "stored-key"
    respx.get(f"{SONARR}/api/v3/system/status").mock(return_value=httpx.Response(401))
    bad = client.post("/api/arr/sonarr/test", headers=admin_headers, json={})
    assert bad.status_code == 502 and "rechazó la clave" in bad.json()["detail"] and "stored-key" not in bad.text
    assert client.post("/api/arr/lidarr/test", headers=admin_headers, json={}).status_code == 422


def _prepared_job(tmp_path, *, kind="movie", tmdb_id=603, folder=True):
    """A job whose files are on disk and whose release is prepared, as it is when it reaches review."""
    target = tmp_path / "media" / ("Dune.2021.1080p-GRP" if folder else "Dune.2021.1080p-GRP.mkv")
    if folder:
        target.mkdir(parents=True)
        (target / "Dune.mkv").write_bytes(b"x")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"x")
    job_id = jobs.new_job(created_by=1, source=str(target), trackers=["EMU"])
    jobs.update_job(job_id, output_path=str(target), release={"name": "Dune", "meta": {"kind": kind, "tmdb_id": tmdb_id, "title": "Dune"}})
    return job_id, target


@respx.mock
def test_adding_a_prepared_job_to_radarr(client, admin_headers, tmp_path):
    job_id, target = _prepared_job(tmp_path)
    assert client.post(f"/api/arr/job/{job_id}").status_code == 401
    assert client.post(f"/api/arr/job/{job_id}", headers=admin_headers).status_code == 409                                  # not configured
    _save(client, admin_headers, radarr={"url": RADARR, "api_key": "k", "quality_profile_id": 4})
    respx.get(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{RADARR}/api/v3/movie/lookup").mock(return_value=httpx.Response(200, json=[{"title": "Dune", "tmdbId": 603}]))
    post = respx.post(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(201, json={"id": 3}))
    respx.post(f"{RADARR}/api/v3/command").mock(return_value=httpx.Response(201, json={}))
    out = client.post(f"/api/arr/job/{job_id}", headers=admin_headers)
    body = out.json()
    assert out.status_code == 200 and (body["status"], body["title"], body["link"], body["program"]) == ("added", "Dune", f"{RADARR}/movie/603", "radarr")
    assert json.loads(post.calls[0].request.content)["path"] == str(target).replace("\\", "/")
    assert any("Añadida a Radarr" in e.message for e in jobs.events_after(job_id))
    audit = client.get("/api/audit", headers=admin_headers, params={"action": "arr.add"}).json()
    assert [(a["action"], a["target"]) for a in audit] == [("arr.add", f"#{job_id}")]


@respx.mock
def test_a_single_file_registers_its_folder_and_the_maps_translate_our_path(client, admin_headers, tmp_path):
    job_id, target = _prepared_job(tmp_path, folder=False)
    ours = str(target.parent).replace("\\", "/")
    _save(client, admin_headers, radarr={"url": RADARR, "api_key": "k", "quality_profile_id": 4}, hook_path_maps=[{"source": "/data/movies", "target": ours}])
    respx.get(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{RADARR}/api/v3/movie/lookup").mock(return_value=httpx.Response(200, json=[{"title": "Dune", "tmdbId": 603}]))
    post = respx.post(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(201, json={}))
    assert client.post(f"/api/arr/job/{job_id}", headers=admin_headers).status_code == 200
    assert json.loads(post.calls[0].request.content)["path"] == "/data/movies"


@respx.mock
def test_a_series_needs_its_tvdb_id_from_tmdb(client, admin_headers, tmp_path):
    job_id, _ = _prepared_job(tmp_path, kind="tv", tmdb_id=1396)
    other, _ = _prepared_job(tmp_path / "other", kind="tv", tmdb_id=2)
    _configure_tmdb(client, admin_headers)
    _save(client, admin_headers, sonarr={"url": SONARR, "api_key": "k", "quality_profile_id": 2})
    respx.get("https://api.themoviedb.org/3/tv/1396/external_ids").mock(return_value=httpx.Response(200, json={"tvdb_id": 81189}))
    respx.get("https://api.themoviedb.org/3/tv/2/external_ids").mock(return_value=httpx.Response(200, json={"tvdb_id": None}))
    respx.get(f"{SONARR}/api/v3/series/lookup", params={"term": "tmdb:2"}).mock(return_value=httpx.Response(200, json=[]))     # Sonarr does not know it either
    respx.get(f"{SONARR}/api/v3/series").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{SONARR}/api/v3/series/lookup", params={"term": "tvdb:81189"}).mock(return_value=httpx.Response(200, json=[{"title": "Breaking Bad", "titleSlug": "bb"}]))
    respx.get(f"{SONARR}/api/v3/languageprofile").mock(return_value=httpx.Response(404))
    respx.post(f"{SONARR}/api/v3/series").mock(return_value=httpx.Response(201, json={}))
    ok = client.post(f"/api/arr/job/{job_id}", headers=admin_headers)
    assert ok.status_code == 200 and ok.json()["program"] == "sonarr" and ok.json()["link"] == f"{SONARR}/series/bb"
    none = client.post(f"/api/arr/job/{other}", headers=admin_headers)
    assert none.status_code == 422 and "TVDB" in none.json()["detail"]


def test_a_job_that_is_not_ready_says_why(client, admin_headers, tmp_path):
    _save(client, admin_headers, radarr={"url": RADARR, "api_key": "k", "quality_profile_id": 4})
    fresh = jobs.new_job(created_by=1, source="/m/x.mkv", trackers=["EMU"])
    assert "aún no ha preparado" in client.post(f"/api/arr/job/{fresh}", headers=admin_headers).json()["detail"]
    no_match, _ = _prepared_job(tmp_path, tmdb_id=None)
    assert "Sin ID de TMDb" in client.post(f"/api/arr/job/{no_match}", headers=admin_headers).json()["detail"]
    gone, target = _prepared_job(tmp_path / "gone")
    import shutil
    shutil.rmtree(target)
    assert "ya no está" in client.post(f"/api/arr/job/{gone}", headers=admin_headers).json()["detail"]
    assert client.post("/api/arr/job/99999", headers=admin_headers).status_code == 404


def test_status_says_which_programs_can_be_told_and_tokens_are_refused(client, admin_headers):
    assert client.get("/api/arr/status", headers=admin_headers).json() == {"radarr": False, "sonarr": False}
    _save(client, admin_headers, radarr={"url": RADARR, "api_key": "k", "quality_profile_id": 4})
    assert client.get("/api/arr/status", headers=admin_headers).json() == {"radarr": True, "sonarr": False}
    token = client.post("/api/tokens", headers=admin_headers, json={"name": "x"}).json()["token"]
    assert client.post("/api/arr/job/1", headers={"Authorization": f"Bearer {token}"}).status_code == 403


# ---- the automatic step in the runner ---------------------------------------------------------------------------------

async def test_the_runner_logs_a_warning_when_telling_the_program_fails_and_never_raises(client, monkeypatch):
    from app import arr_jobs
    runner = client.app.state.runner
    job_id = jobs.new_job(created_by=1, source="/m/x.mkv", trackers=["EMU"])

    async def refuse(_job_id):
        raise ArrError("Radarr rechazó la clave de API")

    monkeypatch.setattr(arr_jobs, "add_job", refuse)
    await runner._tell_arr(job_id)
    event = [e for e in jobs.events_after(job_id) if e.stage == "arr"][-1]
    assert event.level == "warn" and "No se pudo avisar a Radarr/Sonarr" in event.message and "rechazó la clave" in event.message

    async def boom(_job_id):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(arr_jobs, "add_job", boom)
    await runner._tell_arr(job_id)                                          # an unexpected bug is only logged by type
    assert not any("secret detail" in e.message for e in jobs.events_after(job_id))


# ---- the tag every added title gets ----------------------------------------------------------------------------------

@respx.mock
async def test_the_tag_is_found_or_created_and_put_on_the_title():
    respx.get(f"{RADARR}/api/v3/tag").mock(return_value=httpx.Response(200, json=[{"id": 1, "label": "other"}]))
    created = respx.post(f"{RADARR}/api/v3/tag").mock(return_value=httpx.Response(201, json={"id": 7, "label": "autouploadrr"}))
    client = ArrClient("radarr", _cfg())
    assert await _REAL_TAG_IDS(client) == [7] and json.loads(created.calls[0].request.content) == {"label": "autouploadrr"}


@respx.mock
async def test_an_existing_tag_is_reused_without_creating_another():
    respx.get(f"{SONARR}/api/v3/tag").mock(return_value=httpx.Response(200, json=[{"id": 3, "label": "autouploadrr"}]))
    created = respx.post(f"{SONARR}/api/v3/tag").mock(return_value=httpx.Response(201, json={"id": 9}))
    assert await _REAL_TAG_IDS(ArrClient("sonarr", _cfg(SONARR))) == [3] and not created.called


@respx.mock
async def test_no_tag_configured_or_the_program_refusing_it_still_lets_the_title_be_added():
    assert await _REAL_TAG_IDS(ArrClient("radarr", _cfg(tag=""))) == []
    respx.get(f"{RADARR}/api/v3/tag").mock(return_value=httpx.Response(500))
    assert await _REAL_TAG_IDS(ArrClient("radarr", _cfg())) == []


def test_the_tag_is_written_the_way_the_programs_accept_it():
    assert _cfg(tag=" Mi Etiqueta! ").tag == "mi-etiqueta"


@respx.mock
async def test_the_release_group_overwrites_what_the_program_guessed_on_each_file():
    respx.get(f"{RADARR}/api/v3/moviefile", params={"movieId": "9"}).mock(
        return_value=httpx.Response(200, json=[{"id": 5, "releaseGroup": "", "path": "/m/a.mkv"}, {"id": 6, "releaseGroup": "AutoUploadrr"}]))
    put = respx.put(f"{RADARR}/api/v3/moviefile/5").mock(return_value=httpx.Response(202, json={}))
    other = respx.put(f"{RADARR}/api/v3/moviefile/6").mock(return_value=httpx.Response(202, json={}))
    await _REAL_SET_GROUP(ArrClient("radarr", _cfg()), 9)
    assert json.loads(put.calls[0].request.content) == {"id": 5, "releaseGroup": "AutoUploadrr", "path": "/m/a.mkv"} and not other.called


@respx.mock
async def test_an_empty_release_group_or_a_refusal_changes_nothing():
    await _REAL_SET_GROUP(ArrClient("sonarr", _cfg(SONARR, release_group="")), 1)
    respx.get(f"{SONARR}/api/v3/episodefile").mock(return_value=httpx.Response(500))
    await _REAL_SET_GROUP(ArrClient("sonarr", _cfg(SONARR)), 1)


# ---- the quality the program guessed -----------------------------------------------------------------------------

@pytest.mark.asyncio
@respx.mock
async def test_a_quality_guessed_too_low_is_raised_to_the_real_resolution_keeping_the_source():
    definitions = [{"quality": {"id": 5, "name": "WEBDL-720p", "source": "webdl", "resolution": 720}},
                   {"quality": {"id": 3, "name": "WEBDL-1080p", "source": "webdl", "resolution": 1080}},
                   {"quality": {"id": 7, "name": "Bluray-1080p", "source": "bluray", "resolution": 1080}}]
    respx.get(f"{RADARR}/api/v3/qualitydefinition").mock(return_value=httpx.Response(200, json=definitions))
    client = ArrClient("radarr", _cfg())
    guessed = {"quality": definitions[0]["quality"], "revision": {"version": 1}}
    fixed = await client._quality(guessed, 1080)
    assert fixed["quality"]["id"] == 3 and fixed["revision"] == {"version": 1}
    assert await client._quality(guessed, 720) is guessed          # already right: nothing is asked or changed
    assert await client._quality(guessed, None) is guessed
    await client.aclose()


@respx.mock
def test_a_series_tmdb_has_no_tvdb_id_for_is_looked_up_in_sonarr_without_any_thetvdb_key(client, admin_headers, tmp_path):
    job_id, _ = _prepared_job(tmp_path, kind="tv", tmdb_id=2)
    _configure_tmdb(client, admin_headers)
    _save(client, admin_headers, sonarr={"url": SONARR, "api_key": "k", "quality_profile_id": 2})
    respx.get("https://api.themoviedb.org/3/tv/2/external_ids").mock(return_value=httpx.Response(200, json={"tvdb_id": None, "imdb_id": "tt1234567"}))
    by_tmdb = respx.get(f"{SONARR}/api/v3/series/lookup", params={"term": "tmdb:2"}).mock(return_value=httpx.Response(200, json=[]))
    by_imdb = respx.get(f"{SONARR}/api/v3/series/lookup", params={"term": "imdb:tt1234567"}).mock(
        return_value=httpx.Response(200, json=[{"title": "Obscure", "tvdbId": 777, "titleSlug": "obscure"}]))
    respx.get(f"{SONARR}/api/v3/series", params={"tvdbId": "777"}).mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{SONARR}/api/v3/series/lookup", params={"term": "tvdb:777"}).mock(return_value=httpx.Response(200, json=[{"title": "Obscure", "titleSlug": "obscure"}]))
    respx.get(f"{SONARR}/api/v3/languageprofile").mock(return_value=httpx.Response(404))
    respx.post(f"{SONARR}/api/v3/series").mock(return_value=httpx.Response(201, json={}))
    ok = client.post(f"/api/arr/job/{job_id}", headers=admin_headers)
    assert ok.status_code == 200 and by_tmdb.called and by_imdb.called


@respx.mock
def test_series_can_be_searched_by_title_through_sonarr(client, admin_headers):
    assert client.get("/api/arr/series/search", params={"q": "Marsupilami"}, headers=admin_headers).status_code == 409        # Sonarr not set up
    _save(client, admin_headers, sonarr={"url": SONARR, "api_key": "k", "quality_profile_id": 2})
    respx.get(f"{SONARR}/api/v3/series/lookup", params={"term": "Marsupilami"}).mock(return_value=httpx.Response(200, json=[
        {"title": "My Friend Marsupilami", "year": 1993, "tvdbId": 77, "tmdbId": 5, "overview": "x", "remotePoster": "https://art.example/p.jpg"},
        {"title": "No id", "tvdbId": 0}, {"title": "Plain", "tvdbId": 8, "remotePoster": "http://insecure/p.jpg"}]))
    found = client.get("/api/arr/series/search", params={"q": "Marsupilami"}, headers=admin_headers).json()
    assert [(h["tvdb_id"], h["tmdb_id"], h["poster_url"]) for h in found] == [(77, 5, "https://art.example/p.jpg"), (8, None, None)]
