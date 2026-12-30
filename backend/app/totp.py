"""Two-factor codes (TOTP, RFC 6238) and single-use recovery codes, with nothing but the standard library.

The shared secret is stored encrypted with the rest of the secrets. A code is accepted once: the step it belongs to is
remembered, so a code that was watched over a shoulder or sniffed cannot be replayed within its 30 seconds.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

STEP = 30
DIGITS = 6
WINDOW = 1                              # also accept the previous and next step: clocks drift a little
RECOVERY_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"     # no 0/o/1/l/i to misread when copied by hand
RECOVERY_COUNT = 8


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _code(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10**DIGITS)
    return f"{number:0{DIGITS}d}"


def current_step(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // STEP)


def verify(secret: str, code: str, last_step: int = 0, *, now: float | None = None) -> int | None:
    """The step the code belongs to if it is valid and newer than `last_step`, else None."""
    code = "".join(code.split())
    if len(code) != DIGITS or not (code.isascii() and code.isdigit()):   # isdigit() alone accepts other scripts' digits
        return None
    here = current_step(now)
    for step in range(here - WINDOW, here + WINDOW + 1):
        if step > last_step and hmac.compare_digest(_code(secret, step), code):
            return step
    return None


def otpauth_uri(secret: str, account: str, issuer: str = "AutoUploadrr") -> str:
    return f"otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret}&issuer={quote(issuer)}&digits={DIGITS}&period={STEP}"


def new_recovery_codes() -> list[str]:
    def one() -> str:
        raw = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(10))
        return f"{raw[:5]}-{raw[5:]}"
    return [one() for _ in range(RECOVERY_COUNT)]


def hash_recovery(code: str) -> str:
    return hashlib.sha256("".join(code.lower().split()).replace("-", "").encode()).hexdigest()


def use_recovery(hashes: list[str], code: str) -> list[str] | None:
    """The remaining hashes if `code` is one of them (it is consumed), else None."""
    wanted = hash_recovery(code)
    for stored in hashes:
        if hmac.compare_digest(stored, wanted):
            return [h for h in hashes if h != stored]
    return None


def qr_data_uri(uri: str) -> str:
    """The provisioning URI as a QR code, an SVG in a data: URI an <img> can show (black on white whatever the page theme, with a
    quiet border, as scanners need). Made here so the secret is drawn without sending it to any third-party service."""
    import segno

    return segno.make(uri, error="m").svg_data_uri(scale=6, border=3, dark="#000000", light="#ffffff", xmldecl=False)
