import asyncio
from pathlib import Path

import httpx

from app.uploader.description import default_description
from app.uploader.igdb import IgdbClient, apply_game, title_score, title_variants
from app.uploader.models import MediaKind, MediaMetadata, Release
from app.uploader.naming import build_release_name
from app.uploader.pipeline import UploadPipeline
from app.uploader.trackers.unit3d import Unit3dConfig, Unit3dTracker, resolve_ids

GAME = {
    "id": 1070, "name": "Super Mario World", "slug": "super-mario-world", "first_release_date": 658454400, "game_type": 0,
    "summary": "A platformer.", "genres": [{"name": "Platform"}], "platforms": [{"id": 19, "name": "SNES"}],
    "involved_companies": [{"developer": True, "company": {"name": "Nintendo"}}], "cover": {"image_id": "co1"},
    "screenshots": [{"image_id": "sc1"}], "videos": [{"video_id": "abc12345678"}],
}


def _igdb(handler) -> IgdbClient:
    def route(request: httpx.Request) -> httpx.Response:
        if "twitch" in request.url.host:
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        return handler(request)
    return IgdbClient("id", "secret", client=httpx.AsyncClient(transport=httpx.MockTransport(route)))


def test_scoring_and_variants():
    assert title_score("Super Mario World", "Super Mario World") == 1.0
    assert title_score("Final Fantasy VII", "Final Fantasy 7") > 0.9
    assert title_score("Discworld 2", "Discworld") <= 0.55
    assert "Discworld" not in title_variants("Discworld 2")
    assert "Zelda" in title_variants("Zelda: Link")


def test_resolve_high_on_platform():
    seen = []
    def handler(request):
        seen.append(request.content.decode())
        return httpx.Response(200, json=[GAME])
    match = asyncio.run(_igdb(handler).resolve("Super Mario World", "SNES", 1990))
    assert match.confidence == "high" and match.game["id"] == 1070
    assert "platforms = (19)" in seen[0]


def test_resolve_none_and_excluded_types():
    dlc = {**GAME, "game_type": 1}
    match = asyncio.run(_igdb(lambda r: httpx.Response(200, json=[dlc])).resolve("Super Mario World", "SNES"))
    assert match.confidence == "none"


def test_release_and_description():
    meta = apply_game(MediaMetadata(kind=MediaKind.GAME, title="Super Mario World", platform="Super Nintendo", game_files=["a.sfc  1 bytes"]), GAME)
    assert meta.igdb_id == 1070 and meta.year == 1990 and meta.companies == ["Nintendo"]
    assert build_release_name(meta) == "Super.Mario.World.1990.Super.Nintendo"
    text = default_description(Release(path=Path("x"), meta=meta, name="n"))
    assert "[spoiler=GameInfo]" in text and "igdb.com/games/super-mario-world" in text and "[youtube]abc12345678" in text


def test_tracker_ids_and_form_for_a_game():
    cfg = Unit3dConfig(name="T", base_url="https://t.example", api_key="k", announce_url="https://t/a",
                       game_category_ids={"game": 9, "consolas": 11}, game_type_ids={"Game": 20, "PS4": 21})
    meta = MediaMetadata(kind=MediaKind.GAME, title="G", igdb_id=5, release_type="Game", platform_key="PS4")
    assert resolve_ids(cfg, meta) == ({"category_id": 11, "type_id": 21}, [])
    snes = meta.model_copy(update={"platform_key": "SNES"})              # no "arcade" id: the general game category; no SNES type: "Game"
    assert resolve_ids(cfg, snes) == ({"category_id": 9, "type_id": 20}, [])
    moved = cfg.model_copy(update={"game_groups": {"SNES": "consolas"}})
    assert resolve_ids(moved, snes)[0]["category_id"] == 11
    form = Unit3dTracker(cfg)._form(Release(path=Path("x"), meta=meta, name="G"), False)
    assert form["igdb"] == "5" and "resolution_id" not in form and form["mediainfo"] == ""
    missing = resolve_ids(Unit3dConfig(name="T", base_url="https://t", api_key="k", announce_url="a"), meta)[1]
    assert ("category_id", "game") in missing and ("type_id", "Game") in missing


def test_pipeline_prepares_a_game(tmp_path):
    rom = tmp_path / "Super Mario World (USA).sfc"
    rom.write_bytes(b"rom")
    igdb = _igdb(lambda r: httpx.Response(200, json=[GAME]))
    pipe = UploadPipeline(work_dir=tmp_path / "w", igdb=igdb)
    release = asyncio.run(pipe.prepare(rom))
    assert release.meta.kind is MediaKind.GAME and release.meta.igdb_id == 1070
    assert release.name == "Super.Mario.World.1990.Super.Nintendo" and release.mediainfo_text == ""


def test_tracker_settings_edit_game_categories(client, admin_headers):
    body = {"base_url": "https://g.example", "api_key": "k", "announce_url": "https://g.example/a/p"}
    assert client.put("/api/settings/trackers/GT", headers=admin_headers, json=body).status_code == 200
    detail = client.get("/api/settings/trackers/GT", headers=admin_headers).json()
    assert detail["game_category_ids"] == {}
    view = client.get("/api/settings", headers=admin_headers).json()
    assert any(p["key"] == "PS4" and p["default_group"] == "consolas" for p in view["game_platforms"])
    edit = {**body, "game_category_ids": {"game": 3, "consolas": 9}, "game_type_ids": {"PS4": 20}, "game_groups": {"DC": "consolas"}}
    assert client.put("/api/settings/trackers/GT", headers=admin_headers, json=edit).status_code == 200
    after = client.get("/api/settings/trackers/GT", headers=admin_headers).json()
    assert after["game_category_ids"]["consolas"] == 9 and after["game_type_ids"] == {"PS4": 20} and after["game_groups"] == {"DC": "consolas"}
    bad = client.put("/api/settings/trackers/GT", headers=admin_headers, json={**body, "game_groups": {"DC": "nope"}})
    assert bad.status_code == 422
    assert view["game_preset"]["game_category_ids"]["arcade"] == 3


def test_a_tracker_takes_games_by_flag_or_by_having_ids(client, admin_headers):
    base = {"base_url": "https://g.example", "api_key": "k", "announce_url": "https://g.example/a/p"}
    assert Unit3dConfig(name="T", **{k: v for k, v in base.items()}).accepts_games() is False
    assert Unit3dConfig(name="T", **base, game_category_ids={"game": 3}).accepts_games() is True
    assert Unit3dConfig(name="T", **base, game_category_ids={"game": 3}, games=False).accepts_games() is False
    client.put("/api/settings/trackers/NOG", headers=admin_headers, json=base)
    client.put("/api/settings/trackers/YESG", headers=admin_headers, json={**base, "games": True})
    assert client.get("/api/trackers/games", headers=admin_headers).json() == ["YESG"]
    assert client.get("/api/settings/trackers/YESG", headers=admin_headers).json()["games"] is True


def test_preview_warns_when_the_tracker_does_not_take_games():
    from app.uploader.trackers.unit3d import payload_preview
    cfg = Unit3dConfig(name="T", base_url="https://t", api_key="k", announce_url="a")
    meta = MediaMetadata(kind=MediaKind.GAME, title="G", igdb_id=5, platform_key="PS4")
    out = payload_preview(cfg, Release(path=Path("x"), meta=meta, name="G"), False)
    assert any("admite juegos" in p for p in out["problems"])


def test_a_game_is_not_asked_for_video_captures():
    from app.uploader.trackers.unit3d import payload_preview
    cfg = Unit3dConfig(name="T", base_url="https://t", api_key="k", announce_url="a", min_screenshots=3, game_category_ids={"game": 3})
    meta = MediaMetadata(kind=MediaKind.GAME, title="G", igdb_id=5, platform_key="PS4")
    out = payload_preview(cfg, Release(path=Path("x"), meta=meta, name="G"), False)
    assert not any("captura" in p for p in out["problems"])


def _game_job(client, admin_headers):
    from app import jobs
    tracker = {"base_url": "https://t.example", "api_key": "k", "announce_url": "https://t.example/a/P", "games": True,
               "game_category_ids": {"consolas": 9}, "game_type_ids": {"SNES": 4, "PS2": 6}}
    assert client.put("/api/settings/trackers/TG", headers=admin_headers, json=tracker).status_code == 200
    job_id = jobs.new_job(created_by=1, source="/m/Game.iso", trackers=["TG"])
    jobs.update_job(job_id, status="awaiting_review", output_path="/m/Game.iso",
                    release={"path": "/m/Game.iso", "name": "Game", "meta": {"kind": "game", "title": "Game", "igdb_id": 7, "platform_key": "SNES", "platform": "Super Nintendo"}})
    return job_id


def test_a_game_takes_its_images_from_igdb(client, admin_headers, monkeypatch):
    from pathlib import Path

    from app.api import review
    job_id = _game_job(client, admin_headers)
    client.put("/api/settings/general", headers=admin_headers, json={"igdb_client_id": "i", "igdb_client_secret": "s", "image_hosts": [{"kind": "imgbb", "api_key": "k"}]})

    class FakeIgdb:
        def __init__(self, *a): ...
        async def by_id(self, _id): return {"id": 7, "screenshots": [{"image_id": f"s{n}"} for n in range(6)]}
        async def aclose(self): ...

    class FakeHost:
        async def upload(self, path: Path): return f"https://img.example/{path.name}"

    class FakeResp:
        content = b"jpg"
        def raise_for_status(self): ...

    class FakeHttp:
        def __init__(self, *a, **k): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url): return FakeResp()

    monkeypatch.setattr(review, "IgdbClient", FakeIgdb)
    monkeypatch.setattr(review, "build_image_host", lambda kind, key: FakeHost())
    monkeypatch.setattr(review.httpx, "AsyncClient", FakeHttp)
    resp = client.post(f"/api/jobs/{job_id}/screenshots", headers=admin_headers, json={"count": 3})
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["release"]["screenshot_urls"]) == 3
    assert client.post(f"/api/jobs/{job_id}/screenshots", headers=admin_headers, json={"times": "1:00"}).status_code == 422


def test_a_games_type_is_its_platform(client, admin_headers):
    job_id = _game_job(client, admin_headers)
    options = client.post(f"/api/jobs/{job_id}/payload", headers=admin_headers, json={}).json()["options"]
    assert options["types"] == ["PS2", "SNES"]
    ok = client.put(f"/api/jobs/{job_id}/meta", headers=admin_headers, json={"platform_key": "PS2"})
    assert ok.status_code == 200 and ok.json()["release"]["meta"]["platform_key"] == "PS2" and ok.json()["release"]["meta"]["platform"] == "PlayStation 2"
    assert client.put(f"/api/jobs/{job_id}/meta", headers=admin_headers, json={"platform_key": "GBA"}).status_code == 422



def test_the_film_template_also_fills_a_game_with_its_screenshots():
    from app.uploader.description import default_description
    meta = MediaMetadata(kind=MediaKind.GAME, title="G", platform="GBA", trailer_url="https://youtu.be/abcdefghijk")
    release = Release(path=Path("x"), meta=meta, name="G", screenshot_urls=["https://i/1.jpg"])
    text = default_description(release, "{trailer}\n\n{screenshots}")
    assert "[youtube]abcdefghijk[/youtube]" in text and "https://i/1.jpg" in text


def test_the_game_hook_can_move_the_file_before_the_release_is_built(tmp_path):
    rom = tmp_path / "Super Mario World (USA).sfc"
    rom.write_bytes(b"rom")
    library = tmp_path / "library"
    library.mkdir()

    async def move(content, info):
        assert info.platform == "SNES"
        return Path(rom.replace(library / rom.name))

    pipe = UploadPipeline(work_dir=tmp_path / "w", igdb=_igdb(lambda r: httpx.Response(200, json=[GAME])), game_hook=move)
    release = asyncio.run(pipe.prepare(rom))
    assert release.path == library / rom.name and not rom.exists()


def _wikipedia(english: str, page_title: str):
    def handler(request):
        if "wikipedia" in request.url.host:
            return httpx.Response(200, json={"query": {"pages": {"9": {"title": page_title, "index": 1, "langlinks": [{"*": english}]}}}})
        if b"search" in request.content and english.encode() not in request.content:
            return httpx.Response(200, json=[])
        return httpx.Response(200, json=[GAME])
    return handler


def test_a_spanish_title_is_found_through_wikipedia():
    match = asyncio.run(_igdb(_wikipedia("Super Mario World", "Super Mario World")).resolve("Super Mario Mundo", "SNES"))
    assert match.game and match.game["id"] == 1070
    assert match.confidence == "low"          # Wikipedia's page does not look enough like what was asked: only a suggestion


def test_the_wikipedia_bridge_proves_both_hops_to_be_trusted():
    match = asyncio.run(_igdb(_wikipedia("Super Mario World", "Super Mario Wrld")).resolve("Super Mario Wrld", "SNES"))
    assert match.game and match.game["id"] == 1070 and match.confidence in {"high", "low"}


def test_wikipedia_without_a_link_gives_nothing():
    def handler(request):
        if "wikipedia" in request.url.host:
            return httpx.Response(200, json={})
        return httpx.Response(200, json=[])
    assert asyncio.run(_igdb(handler).resolve("Nada de nada", "SNES")).confidence == "none"


def test_a_confirmed_game_is_remembered(client, tmp_path):
    from app import igdb_memory
    assert igdb_memory.recall("SNES", "Super Mario Mundo") is None
    igdb_memory.remember("SNES", "Super  Mario Mundo!", 1070)
    assert igdb_memory.recall("SNES", "super mario mundo") == 1070
    assert igdb_memory.recall("N64", "super mario mundo") is None


def test_the_pipeline_uses_the_remembered_game_without_searching(client, tmp_path):
    from app import igdb_memory
    igdb_memory.remember("SNES", "Super Mario World", 1070)
    rom = tmp_path / "Super Mario World (USA).sfc"
    rom.write_bytes(b"rom")
    bodies = []
    def handler(request):
        bodies.append(request.content.decode())
        return httpx.Response(200, json=[GAME])
    release = asyncio.run(UploadPipeline(work_dir=tmp_path / "w", igdb=_igdb(handler)).prepare(rom))
    assert release.meta.igdb_id == 1070
    assert bodies and all(b.startswith("where id = 1070") for b in bodies)
