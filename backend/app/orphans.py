"""Leftover job folders: job folders and scratch files whose job no longer exists.

A folder counts as a leftover only when its name is a job tag (``job-<id>-<timestamp>``) that no job in the database has,
and it is a real directory directly inside the upload or work folder. Deleting never takes a path from the caller,
only a (kind, name) pair that is checked again against the same rules at that moment.
"""

from __future__ import annotations

import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.db import session_scope
from app.jobs import job_tag
from app.orm import Job

TAG_RE = re.compile(r"^job-\d+-\d+$")


def _roots(upload_root: Path, data_dir: Path) -> dict[str, Path]:
    return {"media": upload_root, "work": data_dir / "work"}


def _size(path: Path) -> int:
    total = 0
    for item in path.rglob("*"):
        try:
            if item.is_file() and not item.is_symlink():
                total += item.stat().st_size
        except OSError:
            continue
    return total


def _known_tags() -> set[str]:
    with session_scope() as db:
        return {job_tag(job) for job in db.scalars(select(Job))}


def _candidate(root: Path, name: str, known: set[str]) -> Path | None:
    """The folder `name` inside `root` if it is a leftover, else None."""
    if not TAG_RE.match(name) or name in known:
        return None
    path = root / name
    if path.is_symlink() or not path.is_dir():
        return None
    return path


def find_orphans(upload_root: Path, data_dir: Path) -> list[dict]:
    known = _known_tags()
    found = []
    for kind, root in _roots(upload_root, data_dir).items():
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir(), key=lambda p: p.name):
            path = _candidate(root, entry.name, known)
            if path is None:
                continue
            modified = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
            found.append({"kind": kind, "name": entry.name, "size": _size(path), "modified": modified.isoformat()})
    return found


def delete_orphans(items: list[tuple[str, str]], upload_root: Path, data_dir: Path) -> dict:
    """Delete the named leftovers that still qualify. Anything else is reported as skipped, not removed."""
    known = _known_tags()
    roots = _roots(upload_root, data_dir)
    deleted, skipped, freed = [], [], 0
    for kind, name in items:
        root = roots.get(kind)
        path = _candidate(root, name, known) if root else None
        if path is None:
            skipped.append({"kind": kind, "name": name})
            continue
        size = _size(path)
        try:
            shutil.rmtree(path)
        except OSError:
            skipped.append({"kind": kind, "name": name})
            continue
        freed += size
        deleted.append({"kind": kind, "name": name})
    return {"deleted": deleted, "skipped": skipped, "freed": freed}
