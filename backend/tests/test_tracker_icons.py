import httpx
import pytest
import respx

from app import trackericons

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 40
TRACKER = {"base_url": "https://tracker.example", "api_key": "k", "announce_url": "https://tracker.example/announce/pk"}


@respx.mock
async def test_the_favicon_is_fetched_once_and_kept(tmp_path):
    route = respx.get("https://tracker.example/favicon.ico").mock(return_value=httpx.Response(200, content=PNG, headers={"content-type": "image/png"}))
    first = await trackericons.icon_for(tmp_path, "https://tracker.example")
    second = await trackericons.icon_for(tmp_path, "https://tracker.example")
    assert first == second == (PNG, "image/png") and route.call_count == 1


@respx.mock
async def test_the_home_page_link_is_used_when_there_is_no_favicon_ico(tmp_path):
    respx.get("https://tracker.example/favicon.ico").mock(return_value=httpx.Response(404))
    respx.get("https://tracker.example/").mock(return_value=httpx.Response(200, text='<html><head><link rel="icon" href="/static/i.png"></head>'))
    respx.get("https://tracker.example/static/i.png").mock(return_value=httpx.Response(200, content=PNG, headers={"content-type": "image/png"}))
    assert await trackericons.icon_for(tmp_path, "https://tracker.example") == (PNG, "image/png")


@respx.mock
@pytest.mark.parametrize("response", [httpx.Response(200, text="<html>not an image</html>", headers={"content-type": "text/html"}),
                                      httpx.Response(200, content=b"x" * 300_000, headers={"content-type": "image/png"}), httpx.Response(500)])
async def test_anything_that_is_not_a_small_image_is_no_icon_and_is_not_retried_at_once(tmp_path, response):
    ico = respx.get("https://tracker.example/favicon.ico").mock(return_value=response)
    respx.get("https://tracker.example/").mock(return_value=httpx.Response(404))
    assert await trackericons.icon_for(tmp_path, "https://tracker.example") is None
    assert await trackericons.icon_for(tmp_path, "https://tracker.example") is None
    assert ico.call_count == 1


@respx.mock
def test_the_endpoint_serves_the_icon_to_a_person_and_404s_without_one(client, admin_headers):
    client.put("/api/settings/trackers/T", headers=admin_headers, json=TRACKER)
    respx.get("https://tracker.example/favicon.ico").mock(return_value=httpx.Response(200, content=PNG, headers={"content-type": "image/png"}))
    out = client.get("/api/trackers/T/icon", headers=admin_headers)
    assert out.status_code == 200 and out.content == PNG and out.headers["content-type"] == "image/png"
    assert client.get("/api/trackers/NOPE/icon", headers=admin_headers).status_code == 404
    assert client.get("/api/trackers/T/icon").status_code == 401
