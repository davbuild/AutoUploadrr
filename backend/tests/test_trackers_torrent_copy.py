import asyncio

import httpx
import pytest
import respx
from torf import Torrent

from app.uploader.models import TrackerResult
from app.uploader.pipeline import UploadPipeline
from app.uploader.torrent import create_torrent
from app.uploader.trackers.unit3d import Unit3dConfig, Unit3dTracker

LINK = "https://emu.example/torrent/download/5.abcdef0123456789"


def _cfg() -> Unit3dConfig:
    return Unit3dConfig(name="EMU", base_url="https://emu.example", api_key="k", announce_url="https://emu.example/a/pk")


def _torrent_bytes(tmp_path, name="theirs", source="EMU") -> bytes:
    content = tmp_path / f"{name}.mkv"
    content.write_bytes(b"x" * 40_000)
    path, _ = create_torrent(content, "https://emu.example/a/pk", tmp_path / f"{name}.torrent", source_tag=source)
    return path.read_bytes()


def _fetch(tracker: Unit3dTracker, url: str | None):
    return asyncio.run(tracker.fetch_torrent(TrackerResult(tracker="EMU", ok=True, url=url)))


@respx.mock
def test_the_trackers_own_copy_is_fetched_from_its_download_link(tmp_path):
    data = _torrent_bytes(tmp_path)
    route = respx.get(LINK).mock(return_value=httpx.Response(200, content=data))
    assert _fetch(Unit3dTracker(_cfg()), LINK) == data and route.call_count == 1


@respx.mock
@pytest.mark.parametrize("url, response", [
    (LINK, httpx.Response(404, content=b"nope")),                                                   # the tracker refuses
    (LINK, httpx.Response(200, content=b"<html>login</html>")),                                     # not a torrent
    (LINK, httpx.Response(302, headers={"Location": "https://elsewhere.example/x"})),               # redirects are not followed
    ("https://emu.example/torrents/5", None),                                                        # a page, not a download link
    ("https://other.example/torrent/download/5.abc", None),                                          # another host is never asked
    ("not a url", None),
    (None, None),
])
def test_anything_else_is_not_used(tmp_path, url, response):
    if response is not None:
        respx.get(LINK).mock(return_value=response)
    assert _fetch(Unit3dTracker(_cfg()), url) is None


class _Tracker(Unit3dTracker):
    def __init__(self, data: bytes | None):
        super().__init__(_cfg())
        self._data = data

    async def fetch_torrent(self, result):
        if self._data is None:
            raise RuntimeError("boom")
        return self._data


def _pipeline(tmp_path, messages):
    return UploadPipeline.__new__(UploadPipeline), messages


def _use(tmp_path, tracker, own_hash):
    messages: list[str] = []
    pipeline = UploadPipeline.__new__(UploadPipeline)
    pipeline._progress = lambda stage, message: messages.append(message)
    path = tmp_path / "generated.torrent"
    path.write_bytes(b"generated")
    asyncio.run(pipeline._use_trackers_copy(tracker, TrackerResult(tracker="EMU", ok=True, url=LINK), path, own_hash))
    return path, messages


def test_the_generated_torrent_is_replaced_by_the_trackers_copy(tmp_path):
    data = _torrent_bytes(tmp_path)
    path, messages = _use(tmp_path, _Tracker(data), "0" * 40)
    assert path.read_bytes() == data and not (tmp_path / "generated.torrent.tmp").exists()
    assert any("copia del .torrent del tracker" in m and "difiere" in m for m in messages)


def test_the_same_hash_is_said_too(tmp_path):
    data = _torrent_bytes(tmp_path)
    own_hash = Torrent.read_stream(__import__("io").BytesIO(data)).infohash
    _, messages = _use(tmp_path, _Tracker(data), own_hash)
    assert any("copia del .torrent del tracker" in m and "difiere" not in m for m in messages)


def test_a_failure_keeps_the_generated_torrent_and_says_so(tmp_path):
    path, messages = _use(tmp_path, _Tracker(None), "0" * 40)
    assert path.read_bytes() == b"generated" and any("se usa la generada" in m for m in messages)
    path, messages = _use(tmp_path, _Tracker(b"d4:spam4:eggse"), "0" * 40)               # it parses as bencode but is not a torrent
    assert path.read_bytes() == b"generated"
