"""Translating a path between what AutoUploadrr sees and what another program sees (qBittorrent, Radarr, Sonarr).

Those programs often run in their own container and see the same folders under another path. A map says which prefix of theirs is which of ours.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class PathMap(BaseModel):
    """`source` is the other program's prefix, `target` is ours."""

    source: str = Field(min_length=1, max_length=500)
    target: str = Field(min_length=1, max_length=500)


def translate(path: str, maps: list[PathMap]) -> str:
    """Swap the first matching prefix of the other program's path for ours (whole path components only)."""
    for m in maps:
        source = m.source.rstrip("/\\")
        if path == source or path.startswith((source + "/", source + "\\")):
            return m.target.rstrip("/\\") + path[len(source):]
    return path
