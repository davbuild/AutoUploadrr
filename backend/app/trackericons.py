"""The icon of each tracker, taken from its own site (``/favicon.ico``, or the ``<link rel="icon">`` of its home page) and kept on disk.

Only the address the administrator typed for the tracker is contacted. What comes back must be a small image, and a failed search is
remembered for a day so a tracker without an icon does not cost a request on every page.
"""

from __future__ import annotations

import hashlib
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

MAX_BYTES = 200_000
RETRY_AFTER = 24 * 3600
_LINK = re.compile(r"<link\b[^>]*\brel=[\"'](?:shortcut )?icon[\"'][^>]*>", re.I)
_HREF = re.compile(r"\bhref=[\"']([^\"']+)[\"']", re.I)
_TYPES = {"image/png", "image/x-icon", "image/vnd.microsoft.icon", "image/svg+xml", "image/gif", "image/jpeg", "image/webp"}


def _paths(directory: Path, base_url: str) -> tuple[Path, Path]:
    key = hashlib.sha256(base_url.encode()).hexdigest()[:20]
    return directory / f"{key}.bin", directory / f"{key}.type"


async def _fetch(client: httpx.AsyncClient, url: str) -> tuple[bytes, str] | None:
    try:
        response = await client.get(url)
    except httpx.HTTPError:
        return None
    kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if response.status_code != 200 or kind not in _TYPES or not response.content or len(response.content) > MAX_BYTES:
        return None
    return response.content, kind


async def _download(base_url: str, client: httpx.AsyncClient) -> tuple[bytes, str] | None:
    root = f"{urlsplit(base_url).scheme}://{urlsplit(base_url).netloc}/"
    found = await _fetch(client, urljoin(root, "/favicon.ico"))
    if found:
        return found
    try:
        page = await client.get(root)
    except httpx.HTTPError:
        return None
    link = _LINK.search(page.text[:100_000]) if page.status_code == 200 else None
    href = _HREF.search(link.group(0)) if link else None
    return await _fetch(client, urljoin(root, href.group(1))) if href else None


async def icon_for(directory: Path, base_url: str, *, client: httpx.AsyncClient | None = None) -> tuple[bytes, str] | None:
    """(image, content type) or None when the tracker has no usable icon."""
    data_file, type_file = _paths(directory, base_url)
    if data_file.is_file() and type_file.is_file():
        return data_file.read_bytes(), type_file.read_text()
    if data_file.with_suffix(".none").is_file() and time.time() - data_file.with_suffix(".none").stat().st_mtime < RETRY_AFTER:
        return None
    own = client is None
    http = client or httpx.AsyncClient(timeout=8, follow_redirects=True, max_redirects=3)
    try:
        found = await _download(base_url, http)
    finally:
        if own:
            await http.aclose()
    directory.mkdir(parents=True, exist_ok=True)
    if found is None:
        data_file.with_suffix(".none").write_text("")
        return None
    data_file.write_bytes(found[0])
    type_file.write_text(found[1])
    data_file.with_suffix(".none").unlink(missing_ok=True)
    return found


def forget(directory: Path, base_url: str) -> None:
    """Drop what is kept for an address (the tracker's address changed, or the icon should be searched again)."""
    for path in (*_paths(directory, base_url), _paths(directory, base_url)[0].with_suffix(".none")):
        path.unlink(missing_ok=True)
