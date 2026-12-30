"""The IGDB game a person confirmed for a title, so the same title is not looked up (and guessed) again.

Kept in a small JSON file under the data folder, keyed by platform and the words of the title (what games.clean_title left of it).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from app.config import get_settings


def _path() -> Path:
    return get_settings().data_dir / "igdb_picks.json"


def _key(platform: str | None, title: str) -> str:
    words = "".join(c.lower() if c.isalnum() else " " for c in title).split()
    return f"{platform or ''}|{' '.join(words)}"


def _load() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def recall(platform: str | None, title: str) -> int | None:
    """The IGDB id confirmed before for this title on this platform, or None."""
    found = _load().get(_key(platform, title))
    return found if isinstance(found, int) and found > 0 else None


def remember(platform: str | None, title: str, igdb_id: int) -> None:
    if igdb_id <= 0 or not _key(platform, title).split("|", 1)[1]:
        return
    picks = _load()
    picks[_key(platform, title)] = int(igdb_id)
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(picks, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
