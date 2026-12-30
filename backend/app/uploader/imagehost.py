from __future__ import annotations

import base64
import re
from pathlib import Path

import httpx
from pydantic import BaseModel


class ImageHostError(RuntimeError):
    pass


class ImageHostConfig(BaseModel):
    kind: str  # a key of IMAGE_HOST_KINDS
    api_key: str = ""


class ImgbbHost:
    """imgbb.com uploader. The API takes the key as a query parameter, so never log the URL."""

    ENDPOINT = "https://api.imgbb.com/1/upload"

    def __init__(self, api_key: str, *, client: httpx.AsyncClient | None = None):
        self._key = api_key
        self._client = client or httpx.AsyncClient(timeout=60)

    async def upload(self, image: Path) -> str:
        payload = base64.b64encode(image.read_bytes()).decode("ascii")
        resp = await self._client.post(self.ENDPOINT, params={"key": self._key}, data={"image": payload})
        try:
            body = resp.json()
        except ValueError:
            raise ImageHostError(f"imgbb returned non-JSON (HTTP {resp.status_code})") from None
        if resp.status_code != 200 or not body.get("success"):
            message = (body.get("error") or {}).get("message", "unknown error")
            raise ImageHostError(f"imgbb upload failed (HTTP {resp.status_code}): {message}")
        return body["data"]["url"]


class CheveretoHost:
    """Chevereto-based hosts (lensdump, ptscreens, oeimg...): POST /api/1/upload with X-API-Key."""

    def __init__(self, base_url: str, api_key: str, *, client: httpx.AsyncClient | None = None):
        self._url = f"{base_url.rstrip('/')}/api/1/upload"
        self._key = api_key
        self._client = client or httpx.AsyncClient(timeout=60)

    async def upload(self, image: Path) -> str:
        resp = await self._client.post(
            self._url,
            headers={"X-API-Key": self._key},
            data={"format": "json"},
            files={"source": (image.name, image.read_bytes(), "image/png")},
        )
        try:
            body = resp.json()
        except ValueError:
            raise ImageHostError(f"{self._url} returned non-JSON (HTTP {resp.status_code})") from None
        url = (body.get("image") or {}).get("url")
        if resp.status_code != 200 or not url:
            message = (body.get("error") or {}).get("message") or body.get("status_txt") or "unknown error"
            raise ImageHostError(f"upload failed (HTTP {resp.status_code}): {message}")
        return url


class PixhostHost:
    """pixhost.to: no key. The API returns a thumbnail URL; the full image lives at the mirrored path."""

    ENDPOINT = "https://api.pixhost.to/images"

    def __init__(self, *, client: httpx.AsyncClient | None = None):
        self._client = client or httpx.AsyncClient(timeout=60)

    async def upload(self, image: Path) -> str:
        resp = await self._client.post(
            self.ENDPOINT,
            data={"content_type": "0"},
            files={"img": (image.name, image.read_bytes(), "image/png")},
            headers={"Accept": "application/json"},
        )
        try:
            thumb = resp.json()["th_url"]
        except (ValueError, KeyError):
            raise ImageHostError(f"pixhost upload failed (HTTP {resp.status_code})") from None
        # https://t123.pixhost.to/thumbs/45/name.png -> https://img123.pixhost.to/images/45/name.png
        return re.sub(r"^https://t(\d+)\.", r"https://img\1.", thumb).replace("/thumbs/", "/images/", 1)


class PtpimgHost:
    """ptpimg.me: multipart with api_key; answers [{"code": ..., "ext": ...}]."""

    ENDPOINT = "https://ptpimg.me/upload.php"

    def __init__(self, api_key: str, *, client: httpx.AsyncClient | None = None):
        self._key = api_key
        self._client = client or httpx.AsyncClient(timeout=60)

    async def upload(self, image: Path) -> str:
        resp = await self._client.post(
            self.ENDPOINT,
            data={"api_key": self._key},
            files={"file-upload[0]": (image.name, image.read_bytes(), "image/png")},
        )
        try:
            item = resp.json()[0]
            return f"https://ptpimg.me/{item['code']}.{item['ext']}"
        except (ValueError, KeyError, IndexError, TypeError):
            raise ImageHostError(f"ptpimg upload failed (HTTP {resp.status_code})") from None


class ImgboxHost:
    """imgbox.com: no key and no official API, so this follows the steps the site's own upload page takes: open the home page (it sets a
    session cookie and carries a CSRF token), ask for an upload token, then post the image with it. If imgbox changes those steps the
    upload fails with a clear message and the next host in the list is used."""

    BASE = "https://imgbox.com"
    _CSRF = (re.compile(r'<meta[^>]+name="csrf-token"[^>]+content="([^"]+)"'), re.compile(r'<meta[^>]+content="([^"]+)"[^>]+name="csrf-token"'))

    def __init__(self, *, client: httpx.AsyncClient | None = None):
        # one client for all three requests: the session cookie from the first one is needed by the others
        self._client = client or httpx.AsyncClient(timeout=60, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (AutoUploadrr)"})

    async def upload(self, image: Path) -> str:
        try:
            home = await self._client.get(self.BASE + "/")
            csrf = next((m.group(1) for rx in self._CSRF if (m := rx.search(home.text))), None)
            if home.status_code != 200 or not csrf:
                raise ImageHostError(f"imgbox is not answering as expected (HTTP {home.status_code})")
            token = await self._client.post(
                self.BASE + "/ajax/token/generate",
                headers={"X-CSRF-Token": csrf, "X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
                data={"gallery": "false", "gallery_title": "", "comments_enabled": "0"},
            )
            try:
                ids = token.json()
                token_id, token_secret = str(ids["token_id"]), str(ids["token_secret"])
            except (ValueError, KeyError, TypeError):
                raise ImageHostError(f"imgbox gave no upload token (HTTP {token.status_code})") from None
            resp = await self._client.post(
                self.BASE + "/upload/process",
                headers={"X-CSRF-Token": csrf, "X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
                data={"token_id": token_id, "token_secret": token_secret, "content_type": "1", "thumbnail_size": "350r",
                      "gallery_id": "null", "gallery_secret": "null", "comments_enabled": "0"},
                files={"files[]": (image.name, image.read_bytes(), "image/png")},
            )
        except httpx.HTTPError as exc:
            raise ImageHostError(f"imgbox could not be reached ({type(exc).__name__})") from None
        try:
            url = resp.json()["files"][0]["original_url"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise ImageHostError(f"imgbox upload failed (HTTP {resp.status_code})") from None
        if not str(url).startswith("https://"):
            raise ImageHostError("imgbox returned an unexpected address")
        return str(url)


# kind -> (needs an API key, builder). Base URLs of Chevereto sites are fixed per kind.
IMAGE_HOST_KINDS: dict[str, bool] = {
    "imgbb": True, "lensdump": True, "ptscreens": True, "oeimg": True, "ptpimg": True, "pixhost": False, "imgbox": False,
}
_CHEVERETO_URLS = {
    "lensdump": "https://lensdump.com",
    "ptscreens": "https://ptscreens.com",
    "oeimg": "https://imgoe.download",
}


def build_image_host(kind: str, api_key: str, *, client: httpx.AsyncClient | None = None):
    if kind == "imgbb":
        return ImgbbHost(api_key, client=client)
    if kind in _CHEVERETO_URLS:
        return CheveretoHost(_CHEVERETO_URLS[kind], api_key, client=client)
    if kind == "ptpimg":
        return PtpimgHost(api_key, client=client)
    if kind == "pixhost":
        return PixhostHost(client=client)
    if kind == "imgbox":
        return ImgboxHost(client=client)
    raise ValueError(f"unsupported image host {kind!r}")


class FallbackHost:
    """Try each host in order, as the ``img_host_N`` list in Uploadrr's config does."""

    def __init__(self, hosts: list):
        if not hosts:
            raise ValueError("FallbackHost needs at least one host")
        self._hosts = hosts

    async def upload(self, image: Path) -> str:
        errors: list[str] = []
        for host in self._hosts:
            try:
                return await host.upload(image)
            except Exception as exc:
                errors.append(f"{type(host).__name__}: {exc}")
        raise ImageHostError("all image hosts failed: " + "; ".join(errors))
