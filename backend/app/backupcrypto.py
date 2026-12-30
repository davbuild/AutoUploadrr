"""Encrypting a backup with its own passphrase.

The passphrase is separate from the app's secret key on purpose: a backup is the file people copy off the machine, and it should
open with something they chose and can write down, not with a key that lives inside the volume it is a backup of. The key is
derived with scrypt and the file is sealed with Fernet (AES-128-CBC + HMAC-SHA256), so a wrong passphrase or a damaged file is
detected rather than producing garbage.
"""

from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

MAGIC = b"AURENC1\n"
SALT_BYTES = 16
SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}
MIN_PASSPHRASE = 10


class WrongPassphrase(Exception):
    """The passphrase does not open this file, or the file is damaged."""


class NotEncrypted(Exception):
    """The file is not one of our encrypted backups."""


def _fernet(passphrase: str, salt: bytes) -> Fernet:
    key = hashlib.scrypt(passphrase.encode(), salt=salt, **SCRYPT)
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_file(source: Path, target: Path, passphrase: str) -> None:
    """Write `target` (atomically) as the encrypted contents of `source`."""
    salt = os.urandom(SALT_BYTES)
    sealed = _fernet(passphrase, salt).encrypt(source.read_bytes())
    partial = target.with_name(target.name + ".part")
    partial.write_bytes(MAGIC + salt + sealed)
    partial.replace(target)


def decrypt_file(source: Path, target: Path, passphrase: str) -> None:
    raw = source.read_bytes()
    if not raw.startswith(MAGIC) or len(raw) <= len(MAGIC) + SALT_BYTES:
        raise NotEncrypted("Ese archivo no es una copia cifrada de esta aplicación")
    salt, sealed = raw[len(MAGIC):len(MAGIC) + SALT_BYTES], raw[len(MAGIC) + SALT_BYTES:]
    try:
        data = _fernet(passphrase, salt).decrypt(sealed)
    except InvalidToken as exc:
        raise WrongPassphrase("Contraseña de la copia incorrecta (o la copia está dañada)") from exc
    target.write_bytes(data)
