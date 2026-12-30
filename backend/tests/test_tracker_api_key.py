import httpx
import pytest

from app.settings_store import load_settings
from app.uploader.trackers.unit3d import Unit3dTracker

BODY = {"base_url": "https://t.example", "announce_url": "https://t.example/announce/pk"}
KEY = "AbCdEf0123456789"


def _put(client, admin_headers, **extra):
    return client.put("/api/settings/trackers/T", headers=admin_headers, json={**BODY, **extra})


def test_saved_key_is_sent_as_is_to_the_tracker(client, admin_headers):
    assert _put(client, admin_headers, api_key=KEY).status_code == 200
    assert load_settings().tracker("T").api_key == KEY
    assert Unit3dTracker(load_settings().tracker("T"))._headers["Authorization"] == f"Bearer {KEY}"


def test_editing_without_a_key_keeps_the_stored_one(client, admin_headers):
    _put(client, admin_headers, api_key=KEY)
    _put(client, admin_headers, api_key=None, min_screenshots=3)
    _put(client, admin_headers, api_key="", min_screenshots=3)
    assert load_settings().tracker("T").api_key == KEY


def test_replacing_the_key_stores_the_new_one(client, admin_headers):
    _put(client, admin_headers, api_key=KEY)
    _put(client, admin_headers, api_key="NEW-KEY-9999")
    assert load_settings().tracker("T").api_key == "NEW-KEY-9999"


@pytest.mark.parametrize("pasted", [f" {KEY}", f"{KEY} ", f"{KEY}\n", f"\t{KEY}\r\n"])
def test_pasted_whitespace_is_not_stored(client, admin_headers, pasted):
    _put(client, admin_headers, api_key=pasted)
    assert load_settings().tracker("T").api_key == KEY


@pytest.mark.asyncio
async def test_check_sends_the_saved_key(client, admin_headers):
    _put(client, admin_headers, api_key=KEY)
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["Authorization"]
        return httpx.Response(401)

    tracker = Unit3dTracker(load_settings().tracker("T"), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    result = await tracker.check_connection()
    assert seen["auth"] == f"Bearer {KEY}"
    assert result["authenticated"] is False
