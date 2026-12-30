"""Changing the secret key that protects stored API keys, 2FA secrets and signs login tokens.

Everything encrypted with the old key is re-encrypted with the new one in ONE database transaction, so either all of it moves
or none does. The new key is written next to the old one first and swapped in afterwards; if the process dies between the
commit and the swap, `recover_pending` decides at the next start which key matches the data and finishes (or undoes) the job.

Only a key kept in the data volume (``.secret_key``, the default) can be rotated here: a key given in AUR_SECRET_KEY lives in
the operator's environment, which this program must not edit.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import secrets
import sqlite3
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select

from app.config import Settings
from app.db import session_scope
from app.orm import KV, User

log = logging.getLogger(__name__)

KEY_FILE = ".secret_key"
PENDING = ".secret_key.new"


class RotationError(Exception):
    """Why the key was not changed, in Spanish."""


def fernet_for(secret: str) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def _reencrypt(value: str, old: Fernet, new: Fernet) -> str:
    return new.encrypt(old.decrypt(value.encode())).decode()


def rotate(settings: Settings, new_secret: str | None = None) -> dict:
    """Move everything to a new key. Returns how many items were re-encrypted."""
    if settings.secret_key:
        raise RotationError("La clave secreta viene de AUR_SECRET_KEY, en tu configuración: cámbiala allí. Solo se puede rotar desde el panel "
                            "cuando está guardada en el volumen de datos (.secret_key), que es lo habitual")
    new_secret = new_secret or secrets.token_urlsafe(48)
    if len(new_secret) < 32:
        raise RotationError("La clave nueva debe tener al menos 32 caracteres")
    old, new = fernet_for(settings.resolved_secret()), fernet_for(new_secret)
    pending = settings.data_dir / PENDING
    pending.write_text(new_secret, encoding="utf-8")
    counts = {"settings": 0, "two_factor": 0}
    try:
        with session_scope() as db:
            for row in db.scalars(select(KV)):
                row.value = _reencrypt(row.value, old, new)
                counts["settings"] += 1
            for user in db.scalars(select(User).where(User.totp_secret.is_not(None))):
                user.totp_secret = _reencrypt(str(user.totp_secret), old, new)
                counts["two_factor"] += 1
    except (InvalidToken, ValueError) as exc:             # something stored does not open with the current key: touch nothing
        pending.unlink(missing_ok=True)
        raise RotationError("Hay datos guardados que no se pueden leer con la clave actual; no se ha cambiado nada") from exc
    except Exception:
        pending.unlink(missing_ok=True)
        raise
    os.replace(pending, settings.data_dir / KEY_FILE)
    return counts


def _opens(secret: str, data_dir: Path) -> bool | None:
    """Does `secret` open the stored data? None when nothing encrypted exists to try."""
    database = data_dir / "app.db"
    if not database.exists():
        return None
    fernet = fernet_for(secret)
    conn = sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True)
    try:
        try:
            samples = [r[0] for r in conn.execute("SELECT value FROM kv LIMIT 1")]
            samples += [r[0] for r in conn.execute("SELECT totp_secret FROM users WHERE totp_secret IS NOT NULL LIMIT 1")]
        except sqlite3.Error:
            return None
    finally:
        conn.close()
    if not samples:
        return None
    try:
        fernet.decrypt(samples[0].encode())
        return True
    except InvalidToken:
        return False


def recover_pending(data_dir: Path) -> str | None:
    """At startup: finish or undo a rotation that was interrupted between its commit and the key swap.

    Returns "finished", "undone" or None (nothing pending, or not decidable)."""
    pending, current = data_dir / PENDING, data_dir / KEY_FILE
    if not pending.exists():
        return None
    new_secret = pending.read_text(encoding="utf-8").strip()
    old_secret = current.read_text(encoding="utf-8").strip() if current.exists() else ""
    if old_secret and _opens(old_secret, data_dir) is not False:
        pending.unlink(missing_ok=True)                  # the data still opens with the old key (or holds nothing): never committed
        log.warning("an unfinished key rotation was discarded")
        return "undone"
    if _opens(new_secret, data_dir):
        os.replace(pending, current)                     # committed, only the swap was missing
        log.warning("an interrupted key rotation was completed")
        return "finished"
    log.error("a pending key rotation file exists but neither key opens the data; left in place")
    return None
