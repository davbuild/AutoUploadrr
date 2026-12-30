"""Restoring a database backup.

Replacing the database under a running server is a recipe for corruption, so a restore is done in two steps: the panel only
*stages* it (after checking the copy is sound), and the swap happens at the next start, before the database is opened. The
database being replaced is first copied to ``backups/pre-restore-*.db`` so the step can be undone.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from app import backupcrypto
from app.backup import backup_dir, backup_path
from app.security import decrypt_json

log = logging.getLogger(__name__)

MARKER = "restore.pending"
RESULT = "restore.result"
REQUIRED_TABLES = {"users", "jobs", "job_events", "kv"}


class RestoreError(Exception):
    """Why a copy cannot be restored, in Spanish."""


def marker_path(data_dir: Path) -> Path:
    return data_dir / MARKER


def pending(data_dir: Path) -> str | None:
    """Name of the backup waiting to be restored at the next start, if any."""
    marker = marker_path(data_dir)
    if not marker.is_file():
        return None
    name = marker.read_text(encoding="utf-8").strip()
    return name if backup_path(data_dir, name) else None


def validate(path: Path) -> None:
    """Raise RestoreError unless this file is a whole, usable database that this installation can read."""
    try:
        # immutable: the file is only read, so SQLite must not create -wal/-shm files next to a copy that is in WAL mode
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro&immutable=1", uri=True)
    except sqlite3.Error as exc:
        raise RestoreError("No se puede abrir la copia como base de datos") from exc
    try:
        try:
            if conn.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise RestoreError("La copia está dañada (falla la comprobación de integridad)")
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        except sqlite3.DatabaseError as exc:
            raise RestoreError("El archivo no es una base de datos válida") from exc
        missing = REQUIRED_TABLES - tables
        if missing:
            raise RestoreError(f"La copia no es de esta aplicación (faltan tablas: {', '.join(sorted(missing))})")
        if conn.execute("SELECT count(*) FROM users").fetchone()[0] < 1:
            raise RestoreError("La copia no tiene ningún usuario: después no podrías entrar al panel")
        row = conn.execute("SELECT value FROM kv WHERE key = 'app'").fetchone()
    finally:
        conn.close()
    if row is not None:
        try:
            decrypt_json(row[0])
        except ValueError as exc:
            raise RestoreError(
                "Los ajustes de la copia están cifrados con otra clave secreta que no es la de esta instalación: "
                "no se podrían leer. Restaura primero el archivo .secret_key de cuando se hizo la copia"
            ) from exc


STAGED = "restore.staged.db"


def _remove_staged(data_dir: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        (data_dir / (STAGED + suffix)).unlink(missing_ok=True)


def stage(data_dir: Path, name: str, passphrase: str | None = None) -> None:
    """Check the backup and mark it to be restored at the next start. A sealed copy is opened now (the passphrase is needed here,
    not at start-up) into a temporary plain file that the start-up swap uses and removes."""
    path = backup_path(data_dir, name)
    if path is None:
        raise RestoreError("No existe esa copia")
    staged = data_dir / STAGED
    _remove_staged(data_dir)
    if name.endswith(".enc"):
        if not passphrase:
            raise RestoreError("Esta copia está cifrada: indica su contraseña")
        try:
            backupcrypto.decrypt_file(path, staged, passphrase)
        except (backupcrypto.WrongPassphrase, backupcrypto.NotEncrypted) as exc:
            raise RestoreError(str(exc)) from exc
        try:
            validate(staged)
        except RestoreError:
            staged.unlink(missing_ok=True)
            raise
    else:
        validate(path)
    (data_dir / RESULT).unlink(missing_ok=True)
    marker_path(data_dir).write_text(name, encoding="utf-8")


def cancel(data_dir: Path) -> bool:
    marker = marker_path(data_dir)
    existed = marker.is_file()
    marker.unlink(missing_ok=True)
    _remove_staged(data_dir)
    return existed


def last_result(data_dir: Path) -> dict | None:
    """What the most recent start-up restore did: {"name", "ok", "message"}."""
    try:
        return json.loads((data_dir / RESULT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _record(data_dir: Path, name: str, ok: bool, message: str) -> None:
    try:
        (data_dir / RESULT).write_text(json.dumps({"name": name, "ok": ok, "message": message}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def apply_pending(data_dir: Path, *, now: datetime | None = None) -> str | None:
    """At startup, before the database is opened: swap in the staged copy. Returns its name, or None if nothing was done.

    Anything wrong leaves the current database untouched and the marker removed, so a bad restore cannot keep the app from starting."""
    marker = marker_path(data_dir)
    if not marker.is_file():
        return None
    name = marker.read_text(encoding="utf-8").strip()
    marker.unlink(missing_ok=True)
    source = backup_path(data_dir, name)
    if name.endswith(".enc"):
        source = data_dir / STAGED if (data_dir / STAGED).is_file() and source is not None else None   # opened when it was staged
    database = data_dir / "app.db"
    try:
        if source is None:
            raise RestoreError("La copia ya no existe")
        validate(source)
        if database.exists():
            stamp = (now or datetime.now(UTC)).strftime("%Y%m%d-%H%M%S")
            safety = backup_dir(data_dir) / f"pre-restore-{stamp}.db"
            current = sqlite3.connect(database)
            try:
                target = sqlite3.connect(safety)
                try:
                    current.backup(target)
                finally:
                    target.close()
            finally:
                current.close()
        staged = data_dir / "app.db.restoring"
        shutil.copyfile(source, staged)
        for leftover in ("app.db-wal", "app.db-shm"):
            (data_dir / leftover).unlink(missing_ok=True)
        os.replace(staged, database)
        _remove_staged(data_dir)
    except (RestoreError, OSError, sqlite3.Error) as exc:
        (data_dir / "app.db.restoring").unlink(missing_ok=True)
        reason = str(exc) if isinstance(exc, RestoreError) else f"Error del sistema ({type(exc).__name__})"
        log.warning("restore of %s not applied: %s", name, reason)
        _record(data_dir, name, False, f"No se aplicó: {reason}. La base de datos actual no se ha tocado.")
        return None
    log.info("database restored from %s", name)
    _record(data_dir, name, True, "Copia restaurada. La base de datos anterior se guardó como pre-restore-*.")
    return name
