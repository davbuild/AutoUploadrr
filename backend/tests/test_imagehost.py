import httpx
import pytest
import respx

from app.uploader.imagehost import (
    CheveretoHost,
    FallbackHost,
    ImageHostError,
    ImgbbHost,
    ImgboxHost,
    PixhostHost,
    PtpimgHost,
    build_image_host,
)


@respx.mock
async def test_imgbb_ok(tmp_path):
    img = tmp_path / "a.png"
    img.write_bytes(b"\x89PNG")
    respx.post("https://api.imgbb.com/1/upload").mock(
        return_value=httpx.Response(200, json={"success": True, "data": {"url": "https://i.ibb.co/x/a.png"}})
    )
    assert await ImgbbHost("k").upload(img) == "https://i.ibb.co/x/a.png"


@respx.mock
async def test_imgbb_error(tmp_path):
    img = tmp_path / "a.png"
    img.write_bytes(b"x")
    respx.post("https://api.imgbb.com/1/upload").mock(
        return_value=httpx.Response(400, json={"error": {"message": "Invalid API v1 key"}})
    )
    with pytest.raises(ImageHostError, match="Invalid API"):
        await ImgbbHost("bad").upload(img)


@pytest.fixture
def png(tmp_path):
    p = tmp_path / "a.png"
    p.write_bytes(b"\x89PNG")
    return p


@respx.mock
async def test_chevereto_ok_and_sends_key_in_header(png):
    route = respx.post("https://lensdump.com/api/1/upload").mock(
        return_value=httpx.Response(200, json={"status_code": 200, "image": {"url": "https://lensdump.com/i/a.png"}})
    )
    url = await build_image_host("lensdump", "the-key").upload(png)
    assert url == "https://lensdump.com/i/a.png"
    request = route.calls.last.request
    assert request.headers["x-api-key"] == "the-key" and "the-key" not in str(request.url)


@respx.mock
async def test_chevereto_error(png):
    respx.post("https://ptscreens.com/api/1/upload").mock(
        return_value=httpx.Response(400, json={"error": {"message": "Invalid API key"}})
    )
    with pytest.raises(ImageHostError, match="Invalid API key"):
        await CheveretoHost("https://ptscreens.com", "bad").upload(png)


@respx.mock
async def test_pixhost_maps_thumb_to_full_image(png):
    respx.post("https://api.pixhost.to/images").mock(
        return_value=httpx.Response(200, json={"th_url": "https://t123.pixhost.to/thumbs/45/a.png"})
    )
    assert await PixhostHost().upload(png) == "https://img123.pixhost.to/images/45/a.png"


@respx.mock
async def test_ptpimg(png):
    respx.post("https://ptpimg.me/upload.php").mock(
        return_value=httpx.Response(200, json=[{"code": "abc123", "ext": "png"}])
    )
    assert await PtpimgHost("k").upload(png) == "https://ptpimg.me/abc123.png"


def test_build_image_host_rejects_unknown():
    with pytest.raises(ValueError):
        build_image_host("flickr", "")


async def test_fallback_uses_next_host(tmp_path):
    class Bad:
        async def upload(self, image):
            raise RuntimeError("down")

    class Good:
        async def upload(self, image):
            return "https://ok/1.png"

    assert await FallbackHost([Bad(), Good()]).upload(tmp_path / "x.png") == "https://ok/1.png"


# ---- imgbox (no official API: the page, then a token, then the image) ---------------------------------------------

HOME = '<html><head><meta name="csrf-token" content="CSRF123" /></head></html>'


def _imgbox(png_url="https://images2.imgbox.com/ab/cd/x.png", *, home=HOME, token=None, process=None):
    respx.get("https://imgbox.com/").mock(return_value=httpx.Response(200, text=home))
    route_token = respx.post("https://imgbox.com/ajax/token/generate").mock(
        return_value=token or httpx.Response(200, json={"token_id": 7, "token_secret": "s3"}))
    route_up = respx.post("https://imgbox.com/upload/process").mock(
        return_value=process or httpx.Response(200, json={"files": [{"original_url": png_url, "thumbnail_url": "https://thumbs2.imgbox.com/t.png"}]}))
    return route_token, route_up


@respx.mock
async def test_imgbox_follows_the_site_steps_and_returns_the_full_image(png):
    route_token, route_up = _imgbox()
    assert await ImgboxHost().upload(png) == "https://images2.imgbox.com/ab/cd/x.png"
    assert route_token.calls[0].request.headers["x-csrf-token"] == "CSRF123"
    body = route_up.calls[0].request.content
    assert route_up.calls[0].request.headers["x-csrf-token"] == "CSRF123" and b"token_id" in body and b"7" in body and b"s3" in body and b"files[]" in body


@respx.mock
async def test_imgbox_accepts_the_meta_tag_in_either_attribute_order(png):
    _imgbox(home='<meta content="OTHER" name="csrf-token">')
    assert await ImgboxHost().upload(png) == "https://images2.imgbox.com/ab/cd/x.png"


@respx.mock
@pytest.mark.parametrize("home, token, process, message", [
    ("<html>no token here</html>", None, None, "not answering as expected"),
    (HOME, httpx.Response(403, text="forbidden"), None, "no upload token"),
    (HOME, None, httpx.Response(500, text="boom"), "upload failed"),
    (HOME, None, httpx.Response(200, json={"files": []}), "upload failed"),
    (HOME, None, httpx.Response(200, json={"files": [{"original_url": "http://insecure.example/x.png"}]}), "unexpected address"),
])
async def test_imgbox_reports_each_way_it_can_break(png, home, token, process, message):
    _imgbox(home=home, token=token, process=process)
    with pytest.raises(ImageHostError, match=message):
        await ImgboxHost().upload(png)


@respx.mock
async def test_imgbox_overloaded_or_unreachable_is_a_clean_error(png):
    respx.get("https://imgbox.com/").mock(return_value=httpx.Response(503, text="<h2>queue full</h2>"))
    with pytest.raises(ImageHostError, match="HTTP 503"):
        await ImgboxHost().upload(png)
    respx.get("https://imgbox.com/").mock(side_effect=httpx.ConnectError("boom for https://imgbox.com/?x=SECRET"))
    with pytest.raises(ImageHostError) as err:
        await ImgboxHost().upload(png)
    assert "ConnectError" in str(err.value) and "SECRET" not in str(err.value)


def test_imgbox_needs_no_key_and_is_built_by_name():
    from app.uploader.imagehost import IMAGE_HOST_KINDS
    assert IMAGE_HOST_KINDS["imgbox"] is False and isinstance(build_image_host("imgbox", ""), ImgboxHost)
