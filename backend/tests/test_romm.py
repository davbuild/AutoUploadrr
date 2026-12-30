import httpx
import respx

from app import jobs
from app.romm import RommClient, RommConfig, platform_key
from app.uploader.games import ROMSET_REASON, analyze
from tests.test_tracker_library import CONFIG

ROMM = "http://romm:8080"
PLATFORMS = [{"id": 1, "name": "Super Nintendo", "igdb_id": 19, "rom_count": 2}, {"id": 2, "name": "PlayStation 2", "igdb_id": 8, "rom_count": 1},
             {"id": 3, "name": "Mystery", "igdb_id": 99999, "rom_count": 1}]
ROMS = [
    {"id": 10, "name": "Super Mario World", "igdb_id": 1070, "platform_id": 1, "fs_path": "roms/snes", "fs_name": "Super Mario World (USA).sfc"},
    {"id": 11, "name": "F-Zero", "igdb_id": 1071, "platform_id": 1, "fs_path": "roms/snes", "fs_name": "F-Zero (USA).sfc"},
    {"id": 12, "name": "Okami", "igdb_id": 2000, "platform_id": 2, "fs_path": "roms/ps2", "fs_name": "Okami (USA).iso"},
    {"id": 13, "name": "Unknown", "igdb_id": None, "platform_id": 3, "fs_path": "roms/x", "fs_name": "u.bin"},
]


def _save_romm(client, headers, mode="auto", **extra):
    body = {"romm": {"url": ROMM, "token": "rmm_" + "a" * 64, "library_path": "/lib", "upload_mode": mode}, **extra}
    resp = client.put("/api/settings/general", headers=headers, json=body)
    assert resp.status_code == 200, resp.text


def _mock_romm():
    respx.get(f"{ROMM}/api/platforms").mock(return_value=httpx.Response(200, json=PLATFORMS))
    respx.get(f"{ROMM}/api/roms").mock(return_value=httpx.Response(200, json={"items": ROMS, "total": len(ROMS)}))


def test_romm_platforms_map_to_ours_through_igdb():
    assert platform_key({"igdb_id": 19}) == "SNES" and platform_key({"igdb_id": 99999}) is None and platform_key({}) is None


@respx.mock
async def test_the_client_reads_every_page_and_a_plain_list():
    calls = []

    def answer(request):
        offset = int(request.url.params["offset"])
        calls.append(offset)
        page = [{"id": n} for n in range(offset, min(offset + 200, 250))]
        return httpx.Response(200, json={"items": page, "total": 250})

    respx.get(f"{ROMM}/api/roms").mock(side_effect=answer)
    client = RommClient(RommConfig(url=ROMM, token="t"))
    assert len(await client.roms()) == 250 and calls == [0, 200]
    respx.get(f"{ROMM}/api/roms").mock(return_value=httpx.Response(200, json=[{"id": 1}]))
    assert len(await client.roms()) == 1
    await client.aclose()


@respx.mock
def test_settings_keep_the_token_and_hide_it(client, admin_headers):
    _save_romm(client, admin_headers, mode="game")
    view = client.get("/api/settings", headers=admin_headers).json()["romm"]
    assert view == {"url": ROMM, "token_set": True, "library_path": "/lib", "upload_mode": "game", "auto_add": True, "move_to_library": False}
    client.put("/api/settings/general", headers=admin_headers, json={"romm": {"url": ROMM, "library_path": "/lib2", "upload_mode": "platform"}})
    view = client.get("/api/settings", headers=admin_headers).json()["romm"]
    assert view["token_set"] is True and view["library_path"] == "/lib2" and view["upload_mode"] == "platform"
    client.put("/api/settings/general", headers=admin_headers, json={"clear_romm": True})
    assert client.get("/api/settings", headers=admin_headers).json()["romm"] is None


@respx.mock
def test_the_connection_test_counts_what_romm_holds(client, admin_headers):
    _mock_romm()
    ok = client.post("/api/romm/test", headers=admin_headers, json={"url": ROMM, "token": "rmm_x"})
    assert ok.status_code == 200 and ok.json()["platforms"] == 3 and ok.json()["roms"] == 4
    respx.get(f"{ROMM}/api/platforms").mock(return_value=httpx.Response(401))
    assert client.post("/api/romm/test", headers=admin_headers, json={"url": ROMM, "token": "bad"}).status_code == 502
    assert client.post("/api/romm/test", headers=admin_headers, json={"url": ROMM}).status_code == 422


def _uploaded_game(igdb_id, platform_key="SNES"):
    job_id = jobs.new_job(created_by=1, source="/lib/roms/snes", trackers=["EMU"])
    jobs.update_job(job_id, release={"name": "x", "meta": {"kind": "game", "igdb_id": igdb_id, "platform_key": platform_key, "title": "x"}},
                    results=[{"tracker": "EMU", "ok": True, "url": "https://emu.example/torrents/5"}])


@respx.mock
def test_games_one_row_each_with_the_upload_marked(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    _save_romm(client, admin_headers, mode="game")
    _mock_romm()
    _uploaded_game(1070)
    rows = client.get("/api/tracker-library/EMU/library", params={"source": "romm"}, headers=admin_headers).json()
    assert [r["title"] for r in rows] == ["Okami", "F-Zero", "Super Mario World"]          # the unknown platform is left out; sorted by system
    mario = rows[2]
    assert mario["uploaded"] is not None and mario["path"] == "/lib/roms/snes/Super Mario World (USA).sfc" and mario["igdb_id"] == 1070
    assert rows[1]["uploaded"] is None and not mario["pack"]


@respx.mock
def test_auto_packs_cartridge_systems_and_keeps_discs_per_game(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    _save_romm(client, admin_headers, mode="auto")
    _mock_romm()
    rows = client.get("/api/tracker-library/EMU/library", params={"source": "romm"}, headers=admin_headers).json()
    packs = [r for r in rows if r["pack"]]
    assert len(packs) == 1 and packs[0]["platform_key"] == "SNES" and packs[0]["path"] == "/lib/roms/snes" and packs[0]["episodes"]["have"] == 2
    assert [r["title"] for r in rows if not r["pack"]] == ["Okami"]
    _uploaded_game(None)                                       # a pack upload carries the system, no IGDB id
    again = client.get("/api/tracker-library/EMU/library", params={"source": "romm"}, headers=admin_headers).json()
    assert next(r for r in again if r["pack"])["uploaded"] is not None


def test_the_library_needs_romm_configured(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    assert client.get("/api/tracker-library/EMU/library", params={"source": "romm"}, headers=admin_headers).status_code == 409
    assert client.get("/api/romm/status", headers=admin_headers).json() == {"romm": False}


@respx.mock
def test_lookup_of_a_game_asks_the_tracker_by_igdb_id(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    route = respx.get(url__regex=r"https://emu\.example/api/torrents/filter.*").mock(return_value=httpx.Response(200, json={"data": [{"attributes": {"name": "Okami.2006.PS2", "size": 5}}]}))
    resp = client.post("/api/duplicates/lookup", headers=admin_headers, json={"igdb_id": 2000, "kind": "game", "trackers": ["EMU"]})
    assert resp.status_code == 200 and resp.json()[0]["total"] == 1
    assert route.calls[0].request.url.params["igdbId"] == "2000"
    assert client.post("/api/duplicates/lookup", headers=admin_headers, json={"kind": "game", "trackers": ["EMU"]}).status_code == 422


def test_a_folder_of_roms_is_a_set():
    info = analyze(__import__("pathlib").Path("/lib/roms/snes"), ["a (USA).sfc", "b (USA).sfc", "c (USA).sfc"])
    assert info and info.reason == ROMSET_REASON and info.is_pack and info.platform == "SNES"
    assert analyze(__import__("pathlib").Path("/x/two"), ["a.sfc", "b.sfc"]) is None


def _game_job(tmp_path, name="Mario (Europe).zip", key="GBA"):
    src = tmp_path / "dl" / name
    src.parent.mkdir()
    src.write_bytes(b"rom")
    job_id = jobs.new_job(created_by=1, source=str(src), trackers=["EMU"])
    jobs.update_job(job_id, output_path=str(src), release={"path": str(src), "name": "x", "meta": {"kind": "game", "title": "Mario", "platform_key": key}})
    return job_id, src


@respx.mock
def test_a_game_is_linked_into_the_library_and_scanned(client, admin_headers, tmp_path):
    library = tmp_path / "lib"
    (library / "roms").mkdir(parents=True)
    _save_romm(client, admin_headers)
    client.put("/api/settings/general", headers=admin_headers, json={"romm": {"url": ROMM, "library_path": str(library), "upload_mode": "game"}})
    respx.get(f"{ROMM}/api/platforms").mock(return_value=httpx.Response(200, json=[{"id": 4, "igdb_id": 24, "fs_slug": "gba"}]))
    scan = respx.post(f"{ROMM}/api/tasks/scan").mock(return_value=httpx.Response(202, json={}))
    job_id, src = _game_job(tmp_path)
    ok = client.post(f"/api/romm/job/{job_id}", headers=admin_headers)
    assert ok.status_code == 200 and ok.json()["status"] == "added" and ok.json()["scanned"] is True and scan.called
    assert (library / "roms" / "gba" / src.name).read_bytes() == b"rom" and src.exists()
    assert client.post(f"/api/romm/job/{job_id}", headers=admin_headers).json()["status"] == "exists"


@respx.mock
def test_a_platform_romm_does_not_have_yet_is_explained(client, admin_headers, tmp_path):
    library = tmp_path / "lib"
    (library / "roms").mkdir(parents=True)
    client.put("/api/settings/general", headers=admin_headers, json={"romm": {"url": ROMM, "token": "rmm_x", "library_path": str(library), "upload_mode": "game"}})
    respx.get(f"{ROMM}/api/platforms").mock(return_value=httpx.Response(200, json=[]))
    job_id, _ = _game_job(tmp_path)
    resp = client.post(f"/api/romm/job/{job_id}", headers=admin_headers)
    assert resp.status_code == 422 and "plataforma" in resp.json()["detail"]


async def test_the_runner_adds_a_game_to_romm_by_itself_and_only_logs_a_failure(client, monkeypatch):
    from app import romm_jobs
    runner = client.app.state.runner
    job_id = jobs.new_job(created_by=1, source="/m/x.zip", trackers=["EMU"])

    async def refuse(_job_id):
        raise romm_jobs.RommError("RomM aún no tiene esa plataforma")

    monkeypatch.setattr(romm_jobs, "add_job", refuse)
    await runner._tell_romm(job_id)
    event = [e for e in jobs.events_after(job_id) if e.stage == "arr"][-1]
    assert event.level == "warn" and "No se pudo añadir a RomM" in event.message

    async def boom(_job_id):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(romm_jobs, "add_job", boom)
    await runner._tell_romm(job_id)
    assert not any("secret detail" in e.message for e in jobs.events_after(job_id))


@respx.mock
async def test_moving_a_game_takes_it_out_of_its_folder_and_the_job_follows(client, admin_headers, tmp_path):
    from app import romm_jobs
    library = tmp_path / "lib"
    (library / "roms").mkdir(parents=True)
    client.put("/api/settings/general", headers=admin_headers, json={"romm": {"url": ROMM, "token": "rmm_x", "library_path": str(library), "upload_mode": "game", "move_to_library": True}})
    respx.get(f"{ROMM}/api/platforms").mock(return_value=httpx.Response(200, json=[{"id": 4, "igdb_id": 24, "fs_slug": "gba"}]))
    respx.post(f"{ROMM}/api/tasks/scan").mock(return_value=httpx.Response(202, json={}))
    job_id, src = _game_job(tmp_path)
    result = await romm_jobs.add_job(job_id, move=True)
    moved = library / "roms" / "gba" / src.name
    assert result["status"] == "added" and moved.read_bytes() == b"rom" and not src.exists()
    job = jobs.get_job(job_id)
    assert job.output_path == str(moved) and job.release["path"] == str(moved)


def test_the_overview_says_which_trackers_take_games(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": CONFIG})
    base = {"base_url": "https://g.example", "api_key": "k", "announce_url": "https://g.example/a/P"}
    client.put("/api/settings/trackers/GAMER", headers=admin_headers, json={**base, "games": True})
    got = {t["name"]: t["games"] for t in client.get("/api/tracker-library", headers=admin_headers).json()}
    assert got["GAMER"] is True and got["EMU"] is False
