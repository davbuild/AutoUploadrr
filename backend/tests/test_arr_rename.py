"""Radarr and Sonarr renaming the files, and AutoUploadrr preparing the release with the new names."""

import json
import shutil
from pathlib import Path

import httpx
import pytest
import respx

from app import arr_jobs, jobs
from app.arr import ArrClient, ArrError
from app.uploader.models import MediaKind
from app.uploader.pipeline import UploadPipeline
from tests.test_arr import RADARR, SONARR, _cfg, _prepared_job, _save


def _fast(kind, url):
    return ArrClient(kind, _cfg(url), poll_every=0, wait_up_to=3)


def _naming_on():
    """Both programs have renaming off until the person turns it on; the tests below that rename assume it is on."""
    respx.get(f"{RADARR}/api/v3/config/naming").mock(return_value=httpx.Response(200, json={"renameMovies": True}))
    respx.get(f"{SONARR}/api/v3/config/naming").mock(return_value=httpx.Response(200, json={"renameEpisodes": True}))


# ---- the client ------------------------------------------------------------------------------------------------------------

@respx.mock
async def test_radarr_renames_after_it_has_seen_the_file_and_the_new_names_come_from_its_proposal():
    _naming_on()
    files = respx.get(f"{RADARR}/api/v3/moviefile", params={"movieId": "9"}).mock(side_effect=[
        httpx.Response(200, json=[]),                                                                    # the rescan is not done yet
        httpx.Response(200, json=[{"id": 11, "path": "/m/Dune.2021.1080p-GRP.mkv"}])])
    respx.get(f"{RADARR}/api/v3/rename", params={"movieId": "9"}).mock(return_value=httpx.Response(
        200, json=[{"movieFileId": 11, "existingPath": "Dune.2021.1080p-GRP.mkv", "newPath": "Dune (2021) Bluray-1080p.mkv"}]))
    command = respx.post(f"{RADARR}/api/v3/command").mock(return_value=httpx.Response(201, json={"id": 5}))
    respx.get(f"{RADARR}/api/v3/command/5").mock(side_effect=[httpx.Response(200, json={"status": "started"}), httpx.Response(200, json={"status": "completed"})])
    out = await _fast("radarr", RADARR).rename(9)
    assert out == {"moves": [{"from": "Dune.2021.1080p-GRP.mkv", "to": "Dune (2021) Bluray-1080p.mkv"}], "renamed": 1} and files.call_count == 2
    assert json.loads(command.calls[0].request.content) == {"name": "RenameFiles", "movieId": 9, "files": [11]}


@respx.mock
async def test_nothing_to_rename_means_no_command():
    _naming_on()
    respx.get(f"{RADARR}/api/v3/moviefile").mock(return_value=httpx.Response(200, json=[{"id": 1, "path": "/m/ok.mkv"}]))
    respx.get(f"{RADARR}/api/v3/rename").mock(return_value=httpx.Response(200, json=[]))
    command = respx.post(f"{RADARR}/api/v3/command").mock(return_value=httpx.Response(201, json={"id": 1}))
    assert await _fast("radarr", RADARR).rename(9) == {"moves": [], "renamed": 0} and not command.called


@respx.mock
async def test_sonarr_renames_episode_files():
    _naming_on()
    respx.get(f"{SONARR}/api/v3/episodefile", params={"seriesId": "5"}).mock(return_value=httpx.Response(200, json=[{"id": 21, "path": "/t/Show.S01E01.mkv"}]))
    respx.get(f"{SONARR}/api/v3/rename", params={"seriesId": "5"}).mock(return_value=httpx.Response(
        200, json=[{"episodeFileId": 21, "existingPath": "Show.S01E01.mkv", "newPath": "Show - S01E01 - Pilot.mkv"}]))
    command = respx.post(f"{SONARR}/api/v3/command").mock(return_value=httpx.Response(201, json={"id": 8}))
    respx.get(f"{SONARR}/api/v3/command/8").mock(return_value=httpx.Response(200, json={"status": "completed"}))
    assert (await _fast("sonarr", SONARR).rename(5))["moves"] == [{"from": "Show.S01E01.mkv", "to": "Show - S01E01 - Pilot.mkv"}]
    assert json.loads(command.calls[0].request.content) == {"name": "RenameFiles", "seriesId": 5, "files": [21]}


@respx.mock
async def test_a_failed_or_slow_program_is_an_error_not_a_hang():
    _naming_on()
    respx.get(f"{RADARR}/api/v3/moviefile").mock(return_value=httpx.Response(200, json=[{"id": 1, "path": "/m/a.mkv"}]))
    respx.get(f"{RADARR}/api/v3/rename").mock(return_value=httpx.Response(200, json=[{"movieFileId": 1, "existingPath": "a.mkv", "newPath": "b.mkv"}]))
    respx.post(f"{RADARR}/api/v3/command").mock(return_value=httpx.Response(201, json={"id": 2}))
    respx.get(f"{RADARR}/api/v3/command/2").mock(return_value=httpx.Response(200, json={"status": "failed"}))
    with pytest.raises(ArrError, match="no pudo terminar"):
        await _fast("radarr", RADARR).rename(9)
    respx.get(f"{RADARR}/api/v3/command/2").mock(return_value=httpx.Response(200, json={"status": "queued"}))
    with pytest.raises(ArrError, match="tarda demasiado"):
        await ArrClient("radarr", _cfg(), poll_every=0.01, wait_up_to=0.03).rename(9)
    respx.get(f"{RADARR}/api/v3/moviefile").mock(return_value=httpx.Response(200, json=[]))
    with pytest.raises(ArrError, match="no ha reconocido"):
        await ArrClient("radarr", _cfg(), poll_every=0.01, wait_up_to=0.03).rename(9)


@respx.mock
async def test_renaming_that_is_switched_off_in_the_program_is_an_error_not_a_silent_nothing():
    respx.get(f"{RADARR}/api/v3/config/naming").mock(return_value=httpx.Response(200, json={"renameMovies": False}))
    with pytest.raises(ArrError, match="Renombrar películas"):
        await _fast("radarr", RADARR).rename(9)
    respx.get(f"{SONARR}/api/v3/config/naming").mock(return_value=httpx.Response(200, json={"renameEpisodes": False}))
    with pytest.raises(ArrError, match="Renombrar episodios"):
        await _fast("sonarr", SONARR).rename(5)


@respx.mock
async def test_a_title_added_by_mistake_can_be_removed_without_touching_its_files():
    movie = respx.delete(f"{RADARR}/api/v3/movie/3").mock(return_value=httpx.Response(200))
    series = respx.delete(f"{SONARR}/api/v3/series/4").mock(return_value=httpx.Response(200))
    await _fast("radarr", RADARR).unregister(3)
    await _fast("sonarr", SONARR).unregister(4)
    assert movie.calls[0].request.url.params["deleteFiles"] == "false" and series.calls[0].request.url.params["deleteFiles"] == "false"


def test_rename_before_upload_is_a_per_program_setting(client, admin_headers):
    _save(client, admin_headers, radarr={"url": RADARR, "api_key": "k", "quality_profile_id": 4, "rename_before_upload": True})
    assert client.get("/api/settings", headers=admin_headers).json()["radarr"]["rename_before_upload"] is True


# ---- the job: rename before preparing, before the release is read ----------------------------------------------------

def _world(tmp_path, client, admin_headers, **kw):
    """A file in its own folder, and Radarr set up to rename."""
    job_id, target = _prepared_job(tmp_path, **kw)
    jobs.update_job(job_id, release=None)                        # not prepared yet
    _save(client, admin_headers, radarr={"url": RADARR, "api_key": "k", "quality_profile_id": 4, "rename_before_upload": True})
    return job_id, target


def _fake_radarr(target: Path, new_name: str, *, tmdb=603):
    """A Radarr that registers the title, sees the file and, on the command, really renames it on disk."""
    _naming_on()
    renamed = target.with_name(new_name)
    respx.get(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{RADARR}/api/v3/movie/lookup").mock(return_value=httpx.Response(200, json=[{"title": "Dune", "tmdbId": tmdb}]))
    respx.post(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(201, json={"id": 3}))

    def on_command(request):
        if json.loads(request.content)["name"] == "RenameFiles":
            target.rename(renamed)                                      # what Radarr does on its disk
        return httpx.Response(201, json={"id": 6})

    respx.post(f"{RADARR}/api/v3/command").mock(side_effect=on_command)
    respx.get(f"{RADARR}/api/v3/command/6").mock(return_value=httpx.Response(200, json={"status": "completed"}))
    respx.get(f"{RADARR}/api/v3/moviefile").mock(return_value=httpx.Response(200, json=[{"id": 1, "path": str(target)}]))
    respx.get(f"{RADARR}/api/v3/rename").mock(return_value=httpx.Response(
        200, json=[{"movieFileId": 1, "existingPath": target.name, "newPath": new_name}]))
    return renamed


@respx.mock
async def test_the_file_is_renamed_and_the_job_points_at_the_new_name(client, admin_headers, tmp_path):
    job_id, target = _world(tmp_path, client, admin_headers, folder=False)
    renamed = _fake_radarr(target, "Dune (2021) Bluray-1080p.mkv")
    new = await arr_jobs.rename_files(job_id, is_movie=True, tmdb_id=603, title="Dune", path=target)
    job = jobs.get_job(job_id)
    assert new == renamed and renamed.is_file() and not target.exists() and job.output_path == str(renamed)
    assert job.arr_ref == "radarr:603:3"
    assert any("Renombrado con Radarr" in e.message and "Dune (2021) Bluray-1080p.mkv" in e.message for e in jobs.events_after(job_id))


def _pipeline_parts(monkeypatch):
    """The file is not a real video: MediaInfo and the stream reading are replaced, everything else in prepare() is the real code."""
    from app.uploader import pipeline as pipeline_module
    monkeypatch.setattr(pipeline_module, "representative_video", lambda path: path)
    monkeypatch.setattr(pipeline_module, "stream_summary", lambda video: None)
    monkeypatch.setattr(pipeline_module, "detect_disc", lambda path: None)
    monkeypatch.setattr(pipeline_module, "apply_mediainfo", lambda meta, streams: meta)
    monkeypatch.setattr(pipeline_module, "mediainfo_text", lambda video: f"Complete name : {video.name}")


@respx.mock
async def test_the_release_is_prepared_from_the_renamed_file(client, admin_headers, tmp_path, monkeypatch):
    """The pipeline asks the hook once the TMDb title is known, then reads the renamed file: its name feeds the metadata."""
    job_id, target = _world(tmp_path, client, admin_headers, folder=False)
    renamed = _fake_radarr(target, "Dune (2021) Bluray-1080p.mkv")
    seen = {}

    async def hook(content, meta):
        seen["asked"] = (content.name, meta.tmdb_id)
        return await arr_jobs.rename_files(job_id, is_movie=True, tmdb_id=int(meta.tmdb_id), title=meta.title, path=content)

    class FakeTmdb:
        async def enrich(self, meta):
            return meta.model_copy(update={"tmdb_id": 603, "kind": MediaKind.MOVIE, "title": "Dune"})

        async def aclose(self):
            pass

    _pipeline_parts(monkeypatch)
    messages = []
    pipe = UploadPipeline(work_dir=tmp_path / "work", tmdb=FakeTmdb(), screenshots=0, rename_hook=hook, progress=lambda stage, msg: messages.append(msg))
    release = await pipe.prepare(target)
    assert seen["asked"] == (target.name, 603)
    assert release.path == renamed and release.mediainfo_text == "Complete name : Dune (2021) Bluray-1080p.mkv"
    assert release.meta.resolution == "1080p" and any("Archivo renombrado" in m for m in messages)


async def test_the_platform_of_the_original_name_survives_the_rename(tmp_path, monkeypatch):
    """Radarr's naming format drops "NF" and "REPACK": the name templates still need them."""
    async def hook(content, meta):
        return content.rename(content.with_name("Dune (2021) WEBDL-1080p.mkv"))

    class FakeTmdb:
        async def enrich(self, meta):
            return meta.model_copy(update={"tmdb_id": 603})

        async def aclose(self):
            pass

    _pipeline_parts(monkeypatch)
    video = tmp_path / "Dune.2021.REPACK.1080p.NF.WEB-DL.DDP5.1.H.264-GRP.mkv"
    video.write_bytes(b"x")
    release = await UploadPipeline(work_dir=tmp_path / "work", tmdb=FakeTmdb(), screenshots=0, rename_hook=hook).prepare(video)
    assert release.path.name == "Dune (2021) WEBDL-1080p.mkv"
    assert release.meta.service == "NF" and release.meta.repack == "REPACK"


async def test_without_a_tmdb_match_the_hook_is_not_even_asked(tmp_path, monkeypatch):
    asked = []

    async def hook(content, meta):
        asked.append(content)

    class NoMatch:
        async def enrich(self, meta):
            return meta

        async def aclose(self):
            pass

    _pipeline_parts(monkeypatch)
    video = tmp_path / "Dune.2021.1080p-GRP.mkv"
    video.write_bytes(b"x")
    await UploadPipeline(work_dir=tmp_path / "work", tmdb=NoMatch(), screenshots=0, rename_hook=hook).prepare(video)
    assert asked == []


@respx.mock
async def test_a_title_radarr_already_has_in_another_folder_is_not_renamed(client, admin_headers, tmp_path):
    job_id, target = _world(tmp_path, client, admin_headers)
    _naming_on()
    respx.get(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(200, json=[{"id": 3, "path": "/library/Dune (2021)"}]))
    with pytest.raises(ArrError, match="otra carpeta"):
        await arr_jobs.rename_files(job_id, is_movie=True, tmdb_id=603, title="Dune", path=target)


@respx.mock
async def test_a_rename_cut_short_is_recovered_on_the_retry(client, admin_headers, tmp_path):
    """The program renamed the file but the job still has the old path (the step failed after): the single video in the folder is the file."""
    job_id, target = _world(tmp_path, client, admin_headers, folder=False)
    renamed = target.with_name("Dune (2021) Bluray-1080p.mkv")
    target.rename(renamed)
    _naming_on()
    respx.get(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(200, json=[{"id": 3, "path": str(target.parent).replace("\\", "/")}]))
    respx.get(f"{RADARR}/api/v3/moviefile").mock(return_value=httpx.Response(200, json=[{"id": 1, "path": str(renamed)}]))
    respx.get(f"{RADARR}/api/v3/rename").mock(return_value=httpx.Response(200, json=[]))
    new = await arr_jobs.rename_files(job_id, is_movie=True, tmdb_id=603, title="Dune", path=target)
    assert new == renamed and jobs.get_job(job_id).output_path == str(renamed)


@respx.mock
async def test_a_corrected_tmdb_match_takes_the_wrong_title_out_of_radarr_first(client, admin_headers, tmp_path):
    job_id, target = _world(tmp_path, client, admin_headers, folder=False)
    jobs.update_job(job_id, arr_ref="radarr:111:7")                           # registered earlier with a wrong match
    renamed = _fake_radarr(target, "Dune (2021) Bluray-1080p.mkv", tmdb=603)
    removed = respx.delete(f"{RADARR}/api/v3/movie/7").mock(return_value=httpx.Response(200))
    await arr_jobs.rename_files(job_id, is_movie=True, tmdb_id=603, title="Dune", path=target)
    assert removed.called and jobs.get_job(job_id).arr_ref == "radarr:603:3" and renamed.is_file()


async def test_programs_without_the_option_a_dry_run_and_a_program_not_set_up(client, admin_headers, tmp_path):
    job_id, target = _world(tmp_path, client, admin_headers)
    _save(client, admin_headers, radarr={"url": RADARR, "api_key": "k", "quality_profile_id": 4, "rename_before_upload": False})
    assert await arr_jobs.rename_files(job_id, is_movie=True, tmdb_id=603, title="Dune", path=target) is None          # option off: nothing
    assert await arr_jobs.rename_files(job_id, is_movie=False, tmdb_id=1, title="x", path=target) is None               # Sonarr not set up
    _save(client, admin_headers, radarr={"url": RADARR, "api_key": "k", "quality_profile_id": 4, "rename_before_upload": True})
    jobs.update_job(job_id, dry_run=True)
    assert await arr_jobs.rename_files(job_id, is_movie=True, tmdb_id=603, title="Dune", path=target) is None
    assert any("no se renombra" in e.message for e in jobs.events_after(job_id))


# ---- the runner ------------------------------------------------------------------------------------------------------------

async def test_a_failed_rename_while_preparing_stops_the_job_before_anything_is_uploaded(client, admin_headers, tmp_path, monkeypatch):
    runner = client.app.state.runner
    job_id, _ = _world(tmp_path, client, admin_headers, folder=False)
    jobs.update_job(job_id, status="processing", stage="prepare")

    async def refuse(*args, **kwargs):
        raise ArrError("Radarr no responde (ConnectError)")

    monkeypatch.setattr(arr_jobs, "rename_files", refuse)

    class FakeTmdb:
        def __init__(self, *args, **kwargs):
            pass

        async def enrich(self, meta):
            return meta.model_copy(update={"tmdb_id": 603, "kind": MediaKind.MOVIE})

        async def aclose(self):
            pass

    _pipeline_parts(monkeypatch)
    monkeypatch.setattr("app.runner.TmdbClient", FakeTmdb)
    from app.settings_store import load_settings, save_settings
    cfg = load_settings()
    cfg.tmdb_api_key = "0123456789abcdef0123456789abcdef"
    save_settings(cfg)
    assert await runner._prepare(job_id) is False
    job = jobs.get_job(job_id)
    assert job.status == "failed" and "No se subió nada" in job.error and "Radarr no responde" in job.error


async def test_at_upload_time_a_title_already_registered_is_not_renamed_again(client, admin_headers, tmp_path, monkeypatch):
    job_id, _ = _prepared_job(tmp_path, folder=False)                         # prepared, with TMDb 603
    _save(client, admin_headers, radarr={"url": RADARR, "api_key": "k", "quality_profile_id": 4, "rename_before_upload": True})
    jobs.update_job(job_id, arr_ref="radarr:603:3")
    called = []

    async def spy(*args, **kwargs):
        called.append(1)

    monkeypatch.setattr(arr_jobs, "rename_files", spy)
    assert (await arr_jobs.rename_job(job_id))["skipped"] is True and called == []
    jobs.update_job(job_id, arr_ref=None)                                      # not registered yet (no match before): it does it now
    await arr_jobs.rename_job(job_id)
    assert called == [1]


# ---- moving the file into the program's library -------------------------------------------------------------------------------

def _library_radarr(target: Path, library: Path, *, has_file=False, copies=False):
    """A Radarr that registers the title in its library folder and, on ManualImport, really moves the file there."""
    _naming_on()
    dest = library / "Dune (2021)" / "Dune (2021) Bluray-1080p.mkv"
    respx.get(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{RADARR}/api/v3/movie/lookup").mock(return_value=httpx.Response(200, json=[{"title": "Dune", "tmdbId": 603}]))
    added = respx.post(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(201, json={"id": 3, "path": str(dest.parent)}))
    respx.get(f"{RADARR}/api/v3/movie/3").mock(return_value=httpx.Response(200, json={"id": 3, "hasFile": has_file}))
    respx.get(f"{RADARR}/api/v3/manualimport").mock(return_value=httpx.Response(200, json=[{
        "path": str(target).replace("\\", "/"), "quality": {"q": 1}, "languages": [{"id": 1}], "releaseGroup": "GRP"}]))
    sent = []

    def on_command(request):
        body = json.loads(request.content)
        sent.append(body)
        if body["name"] == "ManualImport":
            dest.parent.mkdir(parents=True)
            shutil.copy2(target, dest) if copies else target.rename(dest)
        return httpx.Response(201, json={"id": 6})

    respx.post(f"{RADARR}/api/v3/command").mock(side_effect=on_command)
    respx.get(f"{RADARR}/api/v3/command/6").mock(return_value=httpx.Response(200, json={"status": "completed"}))
    respx.get(f"{RADARR}/api/v3/moviefile").mock(return_value=httpx.Response(200, json=[{"id": 1, "path": str(dest)}]))
    return dest, added, sent


@respx.mock
async def test_the_file_is_moved_into_the_library_and_the_job_follows_it(client, admin_headers, tmp_path):
    job_id, target = _world(tmp_path, client, admin_headers, folder=False)
    library = tmp_path / "library"
    _save(client, admin_headers, radarr={"url": RADARR, "api_key": "k", "quality_profile_id": 4, "rename_before_upload": True,
                                         "root_folder": str(library), "move_to_library": True})
    dest, added, sent = _library_radarr(target, library)
    new = await arr_jobs.rename_files(job_id, is_movie=True, tmdb_id=603, title="Dune", path=target)
    assert new == dest and dest.is_file() and not target.exists() and jobs.get_job(job_id).output_path == str(dest)
    body = json.loads(added.calls[0].request.content)
    assert body["rootFolderPath"] == str(library) and "path" not in body
    assert sent[-1]["importMode"] == "move" and sent[-1]["files"][0]["movieId"] == 3 and sent[-1]["files"][0]["releaseGroup"] == "AutoUploadrr"
    assert not any(c["name"] == "RenameFiles" for c in sent)


@respx.mock
async def test_a_movie_the_library_already_has_a_file_for_is_not_overwritten(client, admin_headers, tmp_path):
    job_id, target = _world(tmp_path, client, admin_headers, folder=False)
    library = tmp_path / "library"
    _save(client, admin_headers, radarr={"url": RADARR, "api_key": "k", "quality_profile_id": 4, "rename_before_upload": True,
                                         "root_folder": str(library), "move_to_library": True})
    _library_radarr(target, library, has_file=True)
    with pytest.raises(ArrError, match="ya tiene un archivo"):
        await arr_jobs.rename_files(job_id, is_movie=True, tmdb_id=603, title="Dune", path=target)
    assert target.is_file()


@respx.mock
async def test_a_folder_is_renamed_where_it_is_instead_of_moved(client, admin_headers, tmp_path):
    job_id, target = _world(tmp_path, client, admin_headers, folder=True)
    _save(client, admin_headers, radarr={"url": RADARR, "api_key": "k", "quality_profile_id": 4, "rename_before_upload": True,
                                         "root_folder": str(tmp_path / "library"), "move_to_library": True})
    _naming_on()
    respx.get(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{RADARR}/api/v3/movie/lookup").mock(return_value=httpx.Response(200, json=[{"title": "Dune", "tmdbId": 603}]))
    added = respx.post(f"{RADARR}/api/v3/movie").mock(return_value=httpx.Response(201, json={"id": 3}))
    respx.get(f"{RADARR}/api/v3/moviefile").mock(return_value=httpx.Response(200, json=[{"id": 1, "path": str(target / "Dune.mkv")}]))
    respx.get(f"{RADARR}/api/v3/rename").mock(return_value=httpx.Response(200, json=[]))
    respx.post(f"{RADARR}/api/v3/command").mock(return_value=httpx.Response(201, json={"id": 6}))
    respx.get(f"{RADARR}/api/v3/command/6").mock(return_value=httpx.Response(200, json={"status": "completed"}))
    await arr_jobs.rename_files(job_id, is_movie=True, tmdb_id=603, title="Dune", path=target)
    assert "path" in json.loads(added.calls[0].request.content) and "rootFolderPath" not in json.loads(added.calls[0].request.content)
    assert any("solo un archivo suelto" in e.message for e in jobs.events_after(job_id))


@respx.mock
async def test_a_command_that_fails_once_is_started_again():
    _naming_on()
    respx.get(f"{RADARR}/api/v3/moviefile").mock(return_value=httpx.Response(200, json=[{"id": 1, "path": "/m/a.mkv"}]))
    respx.get(f"{RADARR}/api/v3/rename").mock(return_value=httpx.Response(200, json=[{"movieFileId": 1, "existingPath": "a.mkv", "newPath": "b.mkv"}]))
    command = respx.post(f"{RADARR}/api/v3/command").mock(return_value=httpx.Response(201, json={"id": 2}))
    respx.get(f"{RADARR}/api/v3/command/2").mock(side_effect=[
        httpx.Response(200, json={"status": "failed", "name": "RenameFiles", "message": "busy"}), httpx.Response(200, json={"status": "completed"})])
    assert (await _fast("radarr", RADARR).rename(9))["renamed"] == 1
    assert command.call_count == 2


@respx.mock
async def test_a_file_the_program_copied_instead_of_moved_is_removed(client, admin_headers, tmp_path):
    job_id, target = _world(tmp_path, client, admin_headers, folder=False)
    library = tmp_path / "library"
    _save(client, admin_headers, radarr={"url": RADARR, "api_key": "k", "quality_profile_id": 4, "rename_before_upload": True,
                                         "root_folder": str(library), "move_to_library": True})
    dest, _, _ = _library_radarr(target, library, copies=True)
    await arr_jobs.rename_files(job_id, is_movie=True, tmdb_id=603, title="Dune", path=target)
    assert dest.is_file() and not target.exists()


# ---- a folder of episodes goes into the library one episode at a time --------------------------------------------------------

class _FakeSonarr:
    def __init__(self, library: Path, refuse: str | None = None):
        self.library, self.refuse, self.calls = library, refuse, []

    async def import_episode(self, series_id, source, season, episode, resolution=None):
        self.calls.append((Path(source).name, season, episode))
        if self.refuse and self.refuse in source:
            raise ArrError("Sonarr ya tiene un archivo de este episodio; no lo sobrescribo")
        dest = self.library / "Halo" / f"Season {season:02d}" / Path(source).name
        dest.parent.mkdir(parents=True, exist_ok=True)
        Path(source).rename(dest)
        return str(dest)


def _pack(tmp_path):
    folder = tmp_path / "Halo"
    folder.mkdir()
    for n in (1, 2, 3):
        (folder / f"Halo.S01E0{n}.1080p.WEB-DL-GRP.mkv").write_bytes(b"x")
    job_id = jobs.new_job(created_by=1, source=str(folder), trackers=["EMU"])
    return job_id, folder


async def test_a_folder_of_episodes_is_imported_one_by_one_and_the_job_follows_the_season_folder(tmp_path):
    job_id, folder = _pack(tmp_path)
    fake = _FakeSonarr(tmp_path / "library")
    content = await arr_jobs._import_pack(fake, job_id, 5, folder, [], tmp_path / "library")
    assert [c[1:] for c in fake.calls] == [(1, 1), (1, 2), (1, 3)]
    assert content == tmp_path / "library" / "Halo" / "Season 01" and len(list(content.iterdir())) == 3
    assert jobs.get_job(job_id).output_path == str(content) and not any(folder.glob("*.mkv"))


async def test_an_episode_that_cannot_be_imported_is_reported_but_the_rest_still_go_in(tmp_path):
    job_id, folder = _pack(tmp_path)
    fake = _FakeSonarr(tmp_path / "library", refuse="S01E02")
    with pytest.raises(ArrError, match=r"Importados 2.*S01E02"):
        await arr_jobs._import_pack(fake, job_id, 5, folder, [], tmp_path / "library")
    assert [p.name for p in folder.glob("*.mkv")] == ["Halo.S01E02.1080p.WEB-DL-GRP.mkv"]       # a retry sees only what is left
