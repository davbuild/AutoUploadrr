"""The fake tracker of the test environment (test-env/tracker-stub) has to speak enough UNIT3D for the real client: run the real client against it."""

import importlib.util
import threading
from pathlib import Path

import httpx
import pytest

from app.uploader.models import MediaKind, MediaMetadata, Release
from app.uploader.trackers import Unit3dConfig, Unit3dTracker

STUB = Path(__file__).resolve().parents[2] / "test-env" / "tracker-stub" / "server.py"
pytestmark = pytest.mark.skipif(not STUB.is_file(), reason="needs the test-env folder of the repository")


@pytest.fixture
def stub():
    spec = importlib.util.spec_from_file_location("tracker_stub", STUB)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.UPLOADS.clear()
    server = module.make_server(0)                      # a free port
    port = server.server_address[1]
    module.PUBLIC = f"http://127.0.0.1:{port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}", module
    server.shutdown()


def _tracker(base: str) -> Unit3dTracker:
    cfg = Unit3dConfig(name="STUB", base_url=base, api_key="any", announce_url=f"{base}/announce/pk",
                       category_ids={"movie": 1}, type_ids={"WEB-DL": 4}, resolution_ids={"1080p": 3})
    return Unit3dTracker(cfg)


def _release(tmp_path: Path, name="Blade.Runner.1982.1080p.WEB-DL.H.264-TEST", tmdb=78) -> Release:
    torrent = tmp_path / "x.torrent"
    torrent.write_bytes(b"d4:infod4:name1:xee")
    media = tmp_path / "x.mkv"
    media.write_bytes(b"x" * 100)
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="Blade Runner", year=1982, resolution="1080p", source="WEB-DL", tmdb_id=tmdb)
    return Release(path=media, meta=meta, name=name, torrent_path=torrent)


async def test_the_real_client_connects_uploads_and_then_finds_the_duplicate(stub, tmp_path):
    base, _ = stub
    tracker = _tracker(base)
    probe = await tracker.check_connection()
    assert probe["reachable"] and probe["authenticated"] is True
    assert await tracker.find_duplicate(_release(tmp_path)) is None                      # nothing uploaded yet
    result = await tracker.upload(_release(tmp_path))
    assert result.ok and result.url == f"{base}/torrents/1"
    again = await tracker.find_duplicate(_release(tmp_path))                              # now the same release is a duplicate
    assert again == f"{base}/torrents/1"
    assert await tracker.find_duplicate(_release(tmp_path, name="Other.Film.2001.1080p.WEB-DL-X", tmdb=999)) is None
    await tracker.aclose()


async def test_the_stub_keeps_what_was_sent_and_lists_it(stub, tmp_path):
    base, module = stub
    tracker = _tracker(base)
    await tracker.upload(_release(tmp_path))
    stored = module.UPLOADS[0]["fields"]
    assert stored["name"] == "Blade.Runner.1982.1080p.WEB-DL.H.264-TEST" and stored["tmdb"] == "78" and stored["category_id"] == "1"
    async with httpx.AsyncClient() as http:
        assert "Blade.Runner.1982" in (await http.get(base + "/")).text
        page = await http.get(f"{base}/torrents/1")
        assert page.status_code == 200 and "tmdb" in page.text
        assert (await http.get(f"{base}/torrents/9")).status_code == 404
        assert (await http.get(f"{base}/announce/pk?info_hash=x")).content == b"d8:intervali1800e5:peers0:e"
        assert (await http.post(f"{base}/api/torrents/upload", data={"name": "no file"})).status_code == 422
    await tracker.aclose()
