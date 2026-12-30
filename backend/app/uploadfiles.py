"""File-name and cleanup rules for videos uploaded from the browser (the endpoint is in app/api/uploads.py)."""

from __future__ import annotations

import re
import time
from pathlib import Path

from app.uploader.games import UPLOAD_EXTS
from app.uploader.mediainfo import VIDEO_EXTENSIONS

FOLDER = "uploads"
MAX_NAME = 180
_UNSAFE = re.compile(r'[\x00-\x1f<>:"/\\|?*]')
STALE_PART_SECONDS = 24 * 3600


def clean_name(raw: str) -> str:
    """A file name that stays in its folder, is visible, and is a video. Raises ValueError (Spanish) otherwise."""
    name = _UNSAFE.sub("_", raw.replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")
    if not name:
        raise ValueError("El nombre del archivo no es válido")
    suffix = Path(name).suffix.lower()
    if suffix not in VIDEO_EXTENSIONS and suffix not in UPLOAD_EXTS:
        raise ValueError(f"Solo se aceptan vídeos ({', '.join(sorted(VIDEO_EXTENSIONS))}) y juegos ({', '.join(sorted(UPLOAD_EXTS))})")
    if len(name) > MAX_NAME:
        name = name[: MAX_NAME - len(suffix)].rstrip(" .") + suffix
    return name


def free_name(folder: Path, name: str) -> Path:
    """`name` in `folder`, or `name-1`, `name-2`... if it is taken: an upload never overwrites a file."""
    target = folder / name
    stem, suffix, n = Path(name).stem, Path(name).suffix, 0
    while target.exists() or target.with_name(target.name + ".part").exists():
        n += 1
        target = folder / f"{stem}-{n}{suffix}"
    return target


def sweep_stale_parts(folder: Path, *, now: float | None = None) -> int:
    """Delete half-written uploads left by a crash or a cut connection more than a day ago."""
    if not folder.is_dir():
        return 0
    cutoff = (now or time.time()) - STALE_PART_SECONDS
    removed = 0
    for part in folder.glob("*.part"):
        try:
            if part.is_file() and not part.is_symlink() and part.stat().st_mtime < cutoff:
                part.unlink()
                removed += 1
        except OSError:
            continue
    return removed
