"""Consistent copies of the SQLite database, kept in ``<data>/backups``.

Uses SQLite's online backup, so a copy taken while jobs are running is a valid database (copying app.db by hand
while it is in WAL mode is not). The encryption key (``.secret_key``) is deliberately NOT part of a backup: a file
holding both the data and its key would make the encryption pointless.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app import backupcrypto

NAME_RE = re.compile(r"^(aur|pre-restore)-\d{8}-\d{6}\.db(\.enc)?$")   # pre-restore-*: the database a restore replaced
INTERVAL = timedelta(hours=24)


def backup_dir(data_dir: Path) -> Path:
    return data_dir / "backups"


def list_backups(data_dir: Path) -> list[dict]:
    """Newest first."""
    folder = backup_dir(data_dir)
    if not folder.is_dir():
        return []
    found = []
    for entry in folder.iterdir():
        if NAME_RE.match(entry.name) and entry.is_file() and not entry.is_symlink():
            stat = entry.stat()
            found.append({"name": entry.name, "size": stat.st_size, "encrypted": entry.name.endswith(".enc"),
                          "created": datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat()})
    return sorted(found, key=lambda b: b["name"], reverse=True)


def make_backup(data_dir: Path, *, keep: int, now: datetime | None = None, passphrase: str | None = None) -> dict:
    """Copy the database (sealed with `passphrase` when given), then delete the oldest copies beyond `keep`. Returns the new copy's entry."""
    folder = backup_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%d-%H%M%S")
    final = folder / f"aur-{stamp}.db"
    partial = folder / f"aur-{stamp}.db.part"
    source = sqlite3.connect(data_dir / "app.db")
    try:
        target = sqlite3.connect(partial)
        try:
            source.backup(target)
        finally:
            target.close()
    except Exception:
        partial.unlink(missing_ok=True)
        raise
    finally:
        source.close()
    partial.replace(final)
    if passphrase:
        sealed = final.with_name(final.name + ".enc")
        try:
            backupcrypto.encrypt_file(final, sealed, passphrase)
        finally:
            final.unlink(missing_ok=True)                  # the plain copy never stays next to the sealed one
        final = sealed
    prune(data_dir, keep)
    return next(b for b in list_backups(data_dir) if b["name"] == final.name)


def prune(data_dir: Path, keep: int) -> int:
    """Delete the oldest automatic copies beyond `keep`. Copies made before a restore are never pruned."""
    removed = 0
    for old in [b for b in list_backups(data_dir) if b["name"].startswith("aur-")][max(keep, 1):]:
        (backup_dir(data_dir) / old["name"]).unlink(missing_ok=True)
        removed += 1
    return removed


def backup_path(data_dir: Path, name: str) -> Path | None:
    """The file for `name` if it is one of our backups (a name, never a path), else None."""
    if not NAME_RE.match(name):
        return None
    path = backup_dir(data_dir) / name
    return path if path.is_file() and not path.is_symlink() else None


def is_due(data_dir: Path, now: datetime | None = None) -> bool:
    """True when there is no backup yet or the newest is over a day old."""
    latest = next((b for b in list_backups(data_dir) if b["name"].startswith("aur-")), None)
    if latest is None:
        return True
    return (now or datetime.now(UTC)) - datetime.fromisoformat(latest["created"]) >= INTERVAL
