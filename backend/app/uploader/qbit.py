from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import qbittorrentapi
from pydantic import BaseModel, Field
from torf import Torrent


class QbitConfig(BaseModel):
    host: str = "localhost"
    port: int = 8080
    username: str = "admin"
    password: str = ""
    category: str | None = None
    tags: list[str] = []
    verify_certificate: bool = True  # turn off for a self-signed https WebUI
    content_layout: Literal["Original", "Subfolder", "NoSubfolder"] | None = None
    start_paused: bool = False  # add the torrent stopped instead of seeding right away
    torrent_storage_dir: str | None = None  # keep a copy of every .torrent here (path as this app sees it)
    # Seeding limits applied to each torrent once added. None = leave qBittorrent's own setting alone (today's behaviour).
    seed_ratio_limit: float | None = Field(default=None, ge=0, le=1000)
    seed_time_limit: int | None = Field(default=None, ge=0, le=5_256_000)  # minutes
    seed_action: Literal["none", "pause"] = "none"  # "pause": stop the torrent when a limit is reached; "none": qBittorrent's global action


class QbitError(RuntimeError):
    pass


def seed_torrent(cfg: QbitConfig, torrent_file: Path, content_dir: Path) -> list[str]:
    """Add ``torrent_file`` to qBittorrent pointing at existing data, skipping the hash check.

    ``content_dir`` is the *parent* directory of the release: qBittorrent joins it with the
    torrent's own name, so the data is not copied or moved.

    Returns warnings: applying the seeding limits is best effort and never fails the add.
    """
    conn: dict[str, Any] = dict(
        host=cfg.host, port=cfg.port, username=cfg.username, password=cfg.password,
        VERIFY_WEBUI_CERTIFICATE=cfg.verify_certificate,
    )
    try:
        with qbittorrentapi.Client(**conn) as client:
            result = client.torrents_add(
                torrent_files=str(torrent_file),
                save_path=str(content_dir),
                category=cfg.category,
                tags=cfg.tags or None,
                content_layout=cfg.content_layout,
                is_skip_checking=True,
                # both names: the library sends nothing for is_paused=False alone, and qBittorrent then picks its own default
                is_paused=cfg.start_paused,
                is_stopped=cfg.start_paused,
            )
            if not _accepted(result):
                raise QbitError(f"qBittorrent rejected the torrent: {result!r}")
            return _apply_limits(client, cfg, torrent_file)
    except qbittorrentapi.APIError as exc:
        raise QbitError(f"qBittorrent error: {exc}") from exc


def limits_wanted(cfg: QbitConfig) -> bool:
    return cfg.seed_ratio_limit is not None or cfg.seed_time_limit is not None


def _apply_limits(client: Any, cfg: QbitConfig, torrent_file: Path) -> list[str]:
    """Set the ratio / seeding-time limit (and the action when reached) on the torrent just added."""
    if not limits_wanted(cfg):
        return []
    try:
        info_hash = Torrent.read(torrent_file).infohash
        kwargs: dict[str, Any] = {
            "torrent_hashes": info_hash,
            # -2 = "use the global limit", the value qBittorrent keeps for a limit left unset
            "ratio_limit": -2 if cfg.seed_ratio_limit is None else cfg.seed_ratio_limit,
            "seeding_time_limit": -2 if cfg.seed_time_limit is None else cfg.seed_time_limit,
        }
        if cfg.seed_action == "pause":
            kwargs["share_limit_action"] = "Stop"
        try:
            client.torrents_set_share_limits(**kwargs)
        except TypeError:  # older qbittorrent-api / qBittorrent without a per-torrent action
            kwargs.pop("share_limit_action", None)
            client.torrents_set_share_limits(**kwargs)
            if cfg.seed_action == "pause":
                return ["qBittorrent: esta versión no permite elegir la acción por torrent; se aplicó la acción global de qBittorrent"]
    except Exception as exc:  # noqa: BLE001 - the torrent is already seeding; limits are an extra
        return [f"qBittorrent: no se pudieron aplicar los límites de seeding ({type(exc).__name__}: {exc})"]
    return []


def _accepted(result: object) -> bool:
    """qBittorrent <=4.x answers "Ok."; 5.x answers an object with success/failure counts."""
    if isinstance(result, str):
        return result == "Ok."
    success = getattr(result, "success_count", None)
    failure = getattr(result, "failure_count", None)
    if success is None and isinstance(result, dict):
        success, failure = result.get("success_count"), result.get("failure_count")
    return bool(success) and not failure
