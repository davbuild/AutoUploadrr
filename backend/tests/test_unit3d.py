from pathlib import Path
from types import SimpleNamespace

import httpx
import respx

from app.uploader.models import MediaKind, MediaMetadata, Release
from app.uploader.trackers import Unit3dConfig, Unit3dTracker

CFG = Unit3dConfig(
    name="TEST",
    base_url="https://t.example",
    api_key="k",
    announce_url="https://t.example/announce/pass",
    category_ids={"movie": 1, "tv": 2},
    type_ids={"WEB-DL": 4},
    resolution_ids={"1080p": 3},
)


def _release(tmp_path: Path, **meta_kw) -> Release:
    torrent = tmp_path / "x.torrent"
    torrent.write_bytes(b"d4:infod4:name1:xee")
    meta = MediaMetadata(
        kind=MediaKind.MOVIE, title="Movie", year=2020, resolution="1080p", source="WEB-DL",
        tmdb_id=42, **meta_kw,
    )
    return Release(path=tmp_path, meta=meta, name="Movie.2020.1080p.WEB-DL", torrent_path=torrent)


@respx.mock
async def test_upload_ok(tmp_path):
    route = respx.post("https://t.example/api/torrents/upload").mock(
        return_value=httpx.Response(200, json={"success": True, "data": "https://t.example/dl/1"})
    )
    result = await Unit3dTracker(CFG).upload(_release(tmp_path))
    assert result.ok and result.url == "https://t.example/dl/1"
    assert route.calls.last.request.headers["authorization"] == "Bearer k"


@respx.mock
async def test_upload_error_message(tmp_path):
    respx.post("https://t.example/api/torrents/upload").mock(
        return_value=httpx.Response(422, json={"success": False, "message": "bad name"})
    )
    result = await Unit3dTracker(CFG).upload(_release(tmp_path))
    assert not result.ok and "bad name" in result.error


async def test_missing_id_mapping(tmp_path):
    release = _release(tmp_path)
    release.meta.resolution = "480p"
    result = await Unit3dTracker(CFG).upload(release)
    assert not result.ok and "480p" in result.error


@respx.mock
async def test_duplicate_detected(tmp_path):
    respx.get("https://t.example/api/torrents/filter").mock(
        return_value=httpx.Response(
            200,
            json={"data": [{"attributes": {"name": "movie.2020.1080p.web-dl", "details_link": "https://t.example/t/9"}}]},
        )
    )
    assert await Unit3dTracker(CFG).find_duplicate(_release(tmp_path)) == "https://t.example/t/9"


@respx.mock
async def test_upload_rejection_keeps_the_detail(tmp_path):
    respx.post("https://t.example/api/torrents/upload").mock(return_value=httpx.Response(
        404, json={"success": False, "message": "Validation Error.", "data": {"name": ["The name is taken."], "tmdb": ["Required."]}}
    ))
    result = await Unit3dTracker(CFG).upload(_release(tmp_path))
    assert result.error == "HTTP 404: Validation Error. — name: The name is taken.; tmdb: Required."


@respx.mock
async def test_duplicate_searches_are_never_the_same_address(tmp_path, monkeypatch):
    route = respx.get("https://t.example/api/torrents/filter").mock(return_value=httpx.Response(200, json={"data": []}))
    clock = iter([100.0, 101.0, 102.0, 103.0])
    monkeypatch.setattr("app.uploader.trackers.unit3d.time", SimpleNamespace(time=lambda: next(clock)))   # only this module's clock
    tracker, release = Unit3dTracker(CFG), _release(tmp_path)
    await tracker.find_duplicate(release)
    await tracker.find_duplicate(release)
    await tracker.lookup(42)
    await tracker.lookup_game(7)
    assert [call.request.url.params["_"] for call in route.calls] == ["100.000", "101.000", "102.000", "103.000"]
