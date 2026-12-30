from __future__ import annotations

import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings

ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def password_fingerprint(password_hash: str) -> str:
    """Short digest of the stored hash. Tokens carry it, so changing the password ends old sessions."""
    return hashlib.sha256(password_hash.encode()).hexdigest()[:16]


def create_token(user_id: int, role: str, password_hash: str, session_id: str) -> str:
    settings = get_settings()
    exp = datetime.now(UTC) + timedelta(minutes=settings.token_ttl_minutes)
    claims = {"sub": str(user_id), "role": role, "pv": password_fingerprint(password_hash), "jti": session_id, "exp": exp}
    return jwt.encode(claims, settings.resolved_secret(), ALGORITHM)


def decode_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, get_settings().resolved_secret(), algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None


def _fernet() -> Fernet:
    digest = hashlib.sha256(get_settings().resolved_secret().encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_json(value: object) -> str:
    return _fernet().encrypt(json.dumps(value).encode()).decode()


def decrypt_json(token: str) -> object:
    try:
        return json.loads(_fernet().decrypt(token.encode()))
    except InvalidToken as exc:
        raise ValueError("stored secret cannot be decrypted (secret key changed?)") from exc
