"""RomM, the ROM library manager: what it holds, so AutoUploadrr can list the games and upload them like Radarr's movies.

Read-only except for the scan RomM is asked to run. The client token goes in the Authorization header (`rmm_` + 64 hex characters, scopes
`roms.read` and `platforms.read`; `tasks.run` only to start a scan). A ROM's file is `{library}/{fs_path}/{fs_name}`: RomM lays the library out as
`roms/{platform folder}/{game}`, and `library_path` is where AutoUploadrr sees the folder that contains that `roms` folder.
"""

from __future__ import annotations

import posixpath
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field, field_validator

from app.uploader.games import PLATFORMS

UploadMode = Literal["auto", "game", "platform"]
PAGE = 200
MAX_ROMS = 20_000


class RommError(RuntimeError):
    """Never carries the token or the full address: the message is built by hand."""


class RommConfig(BaseModel):
    url: str
    token: str = ""                                          # stored encrypted, never returned by the API
    library_path: str = Field(default="", max_length=500)    # the folder holding RomM's `roms` folder, as AutoUploadrr sees it
    move_to_library: bool = False                            # move the file into the library (and seed from there) instead of linking it
    auto_add: bool = True                                    # link a game into the library by itself when its upload starts
    upload_mode: UploadMode = "auto"                         # one torrent per game, one per platform, or by the kind of system

    @field_validator("url")
    @classmethod
    def _url(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        parts = urlsplit(v)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
            raise ValueError("la dirección debe ser http(s)://host:puerto, sin usuario ni contraseña")
        return v

    @property
    def ready(self) -> bool:
        return bool(self.url and self.token and self.library_path.strip())


def platform_key(platform: dict) -> str | None:
    """Our platform key for one of RomM's platforms, through the IGDB id both sides carry."""
    igdb = platform.get("igdb_id")
    if not igdb:
        return None
    return next((key for key, (_name, ids) in PLATFORMS.items() if int(igdb) in ids), None)


class RommClient:
    def __init__(self, config: RommConfig, *, client: httpx.AsyncClient | None = None):
        self._cfg = config
        self._client = client or httpx.AsyncClient(timeout=30)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _call(self, method: str, path: str, *, params: dict | None = None, ok: tuple[int, ...] = (200,)) -> Any:
        try:
            resp = await self._client.request(method, f"{self._cfg.url}/api{path}", params=params, headers={"Authorization": f"Bearer {self._cfg.token}"})
        except httpx.HTTPError as exc:
            raise RommError(f"RomM no responde ({type(exc).__name__})") from None
        if resp.status_code in (401, 403):
            raise RommError("RomM rechazó el token (¿tiene los permisos roms.read y platforms.read?)")
        if resp.status_code == 404:
            raise RommError(f"RomM no tiene {path} (¿la dirección apunta a RomM?)")
        if resp.status_code not in ok:
            raise RommError(f"RomM respondió {resp.status_code}")
        try:
            return resp.json()
        except ValueError:
            raise RommError("RomM no devolvió JSON (¿la dirección es la de RomM?)") from None

    async def platforms(self) -> list[dict]:
        found = await self._call("GET", "/platforms")
        return [p for p in found if isinstance(p, dict) and "id" in p] if isinstance(found, list) else []

    async def roms(self) -> list[dict]:
        """Every ROM of the library. Newer RomM pages the answer ({"items": [...], "total": n}); older ones return the list at once."""
        out: list[dict] = []
        offset = 0
        while len(out) < MAX_ROMS:
            data = await self._call("GET", "/roms", params={"limit": PAGE, "offset": offset})
            items = data.get("items") if isinstance(data, dict) else data
            if not isinstance(items, list) or not items:
                break
            out.extend(r for r in items if isinstance(r, dict))
            total = data.get("total") if isinstance(data, dict) else None
            offset += len(items)
            if len(items) < PAGE or (total is not None and offset >= int(total)):
                break
        return out

    async def scan(self) -> None:
        """Ask RomM to look for new files (needs the `tasks.run` scope)."""
        await self._call("POST", "/tasks/scan", ok=(200, 201, 202))

    async def status(self) -> dict:
        platforms = await self.platforms()
        return {"platforms": len(platforms), "roms": sum(int(p.get("rom_count") or 0) for p in platforms)}


def rom_path(library: str, rom: dict) -> str:
    """Where a ROM's file is, as AutoUploadrr sees it."""
    base = library.replace("\\", "/").rstrip("/")
    return posixpath.join(base, str(rom.get("fs_path") or "").strip("/"), str(rom.get("fs_name") or ""))
