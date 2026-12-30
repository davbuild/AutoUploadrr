"""Sessions the server knows about, so they can be listed and ended one by one.

A login token is only valid while its session row exists: deleting the row (or all of a user's rows) ends that login
immediately, without waiting for the token to expire. The row also tells the owner where and when each login was made.
"""

from __future__ import annotations

import re
import secrets
from datetime import UTC, timedelta

from fastapi import Request
from sqlalchemy import delete, select

from app.clientip import client_ip
from app.config import get_settings
from app.db import affected, session_scope
from app.orm import UserSession, utcnow

TOUCH_EVERY = timedelta(minutes=1)
MAX_AGENT = 200


def describe_agent(agent: str) -> str:
    """"Chrome en Windows" from a User-Agent, or the program's name for scripts. Deliberately rough: it only helps the owner
    recognise a row."""
    if not agent:
        return "Desconocido"
    lowered = agent.lower()
    for marker, name in (("curl/", "curl"), ("python-requests", "Python"), ("python-httpx", "Python"), ("httpie", "HTTPie"),
                         ("sonarr", "Sonarr"), ("radarr", "Radarr"), ("autobrr", "autobrr"), ("postman", "Postman")):
        if marker in lowered:
            return f"Script ({name})"
    browser = next((name for marker, name in (("edg/", "Edge"), ("opr/", "Opera"), ("firefox/", "Firefox"), ("chrome/", "Chrome"),
                                              ("safari/", "Safari")) if marker in lowered), None)
    system = next((name for marker, name in (("windows", "Windows"), ("android", "Android"), ("iphone", "iOS"), ("ipad", "iPadOS"),
                                             ("mac os x", "macOS"), ("cros", "ChromeOS"), ("linux", "Linux")) if marker in lowered), None)
    if browser and system:
        return f"{browser} en {system}"
    return browser or system or re.sub(r"[^\w ./-]", "", agent)[:40] or "Desconocido"


def create(request: Request, user_id: int) -> str:
    """Record a new login and return its id (it goes inside the token)."""
    session_id = secrets.token_hex(16)
    with session_scope() as db:
        db.add(UserSession(
            id=session_id, user_id=user_id, ip=client_ip(request, get_settings().trusted_networks)[:64],
            agent=request.headers.get("user-agent", "")[:MAX_AGENT],
            expires_at=utcnow() + timedelta(minutes=get_settings().token_ttl_minutes),
        ))
    return session_id


def valid(session_id: str | None, user_id: int) -> bool:
    """Is this login still alive? Also notes that it was just used (at most once a minute)."""
    if not session_id:
        return False
    now = utcnow()
    with session_scope() as db:
        row = db.get(UserSession, session_id)
        if row is None or row.user_id != user_id:
            return False
        expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=UTC)
        if expires <= now:
            db.delete(row)
            return False
        seen = row.last_seen_at if row.last_seen_at.tzinfo else row.last_seen_at.replace(tzinfo=UTC)
        if now - seen >= TOUCH_EVERY:
            row.last_seen_at = now
        return True


def listing(user_id: int, current: str | None) -> list[dict]:
    with session_scope() as db:
        rows = db.scalars(select(UserSession).where(UserSession.user_id == user_id).order_by(UserSession.last_seen_at.desc()))
        return [{
            "id": r.id, "device": describe_agent(r.agent), "ip": r.ip, "created_at": r.created_at.isoformat(),
            "last_seen_at": r.last_seen_at.isoformat(), "current": r.id == current,
        } for r in rows]


def revoke(user_id: int, session_id: str) -> bool:
    with session_scope() as db:
        row = db.get(UserSession, session_id)
        if row is None or row.user_id != user_id:
            return False
        db.delete(row)
        return True


def revoke_all(user_id: int, *, keep: str | None = None) -> int:
    """End every login of a user (except `keep`). Returns how many."""
    with session_scope() as db:
        query = delete(UserSession).where(UserSession.user_id == user_id)
        if keep:
            query = query.where(UserSession.id != keep)
        return affected(db.execute(query))


def revoke_all_everyone() -> int:
    """End every login of every user (after the signing key changed)."""
    with session_scope() as db:
        return affected(db.execute(delete(UserSession)))


def prune_expired() -> int:
    with session_scope() as db:
        return affected(db.execute(delete(UserSession).where(UserSession.expires_at < utcnow())))
