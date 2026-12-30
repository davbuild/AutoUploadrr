"""Personal API tokens, for scripts and other programs (Sonarr, Radarr, autobrr, curl...) that cannot log in like a person.

A token is long and random, shown once when it is created and stored only as a SHA-256 digest (a leaked database does not
leak working tokens). It acts as its owner, but only on the few routes listed in ``TOKEN_ROUTES``: it can create and read jobs,
never approve an upload, read settings or manage users.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import timedelta

from sqlalchemy import select

from app.db import session_scope
from app.orm import ApiToken, User, utcnow

PREFIX = "aur_"
MAX_PER_USER = 20
TOUCH_EVERY = timedelta(minutes=1)        # last_used_at is not rewritten on every request

# (method, path pattern) a token may call. Anything else needs a real login.
TOKEN_ROUTES = (
    ("POST", re.compile(r"^/api/jobs$")),
    ("GET", re.compile(r"^/api/jobs$")),
    ("GET", re.compile(r"^/api/jobs/options$")),    # which trackers a job can go to; names only
    ("GET", re.compile(r"^/api/jobs/\d+$")),
    ("GET", re.compile(r"^/api/metrics$")),         # a Prometheus scrape; the route itself still requires an administrator
)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return PREFIX + secrets.token_urlsafe(32)


def allowed(method: str, path: str) -> bool:
    return any(method == m and pattern.match(path) for m, pattern in TOKEN_ROUTES)


def token_dict(row: ApiToken) -> dict:
    return {"id": row.id, "name": row.name, "prefix": row.prefix, "created_at": row.created_at,
            "last_used_at": row.last_used_at}


def create(user_id: int, name: str) -> tuple[dict, str]:
    """(the stored token's public fields, the token itself). The token cannot be recovered afterwards."""
    token = new_token()
    with session_scope() as db:
        row = ApiToken(user_id=user_id, name=name, token_hash=hash_token(token), prefix=token[: len(PREFIX) + 4])
        db.add(row)
        db.flush()
        return token_dict(row), token


def count(user_id: int) -> int:
    with session_scope() as db:
        return len(list(db.scalars(select(ApiToken.id).where(ApiToken.user_id == user_id))))


def listing(user_id: int) -> list[dict]:
    with session_scope() as db:
        rows = db.scalars(select(ApiToken).where(ApiToken.user_id == user_id).order_by(ApiToken.id.desc()))
        return [token_dict(r) for r in rows]


def revoke(user_id: int, token_id: int) -> bool:
    with session_scope() as db:
        row = db.get(ApiToken, token_id)
        if row is None or row.user_id != user_id:
            return False
        db.delete(row)
        return True


def authenticate(token: str) -> User | None:
    """The owner of a valid token, or None."""
    if not token.startswith(PREFIX):
        return None
    digest = hash_token(token)
    now = utcnow()
    with session_scope() as db:
        row = db.scalar(select(ApiToken).where(ApiToken.token_hash == digest))
        if row is None or not secrets.compare_digest(row.token_hash, digest):
            return None
        user = db.get(User, row.user_id)
        last = row.last_used_at
        if last is not None and last.tzinfo is None:
            last = last.replace(tzinfo=now.tzinfo)
        if user is not None and (last is None or now - last >= TOUCH_EVERY):
            row.last_used_at = now
        return user
