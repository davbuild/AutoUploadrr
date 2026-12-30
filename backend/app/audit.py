"""A record of who did what: sign-ins, approvals, uploads, changes to settings, tokens and accounts.

Entries are kept even when the user they name is later deleted (the address is copied in). They hold names and outcomes,
never secrets: callers pass what changed, not the values.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from fastapi import Request
from sqlalchemy import ColumnElement, delete, func, or_, select

from app.clientip import client_ip
from app.config import get_settings
from app.db import affected, session_scope
from app.orm import AuditEntry, User, utcnow

log = logging.getLogger(__name__)

RETENTION_DAYS = 365
MAX_DETAIL = 600


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def actor_of(request: Request | None) -> User | None:
    return getattr(request.state, "actor", None) if request is not None else None


def record(
    action: str, *, request: Request | None = None, user: User | None = None, email: str = "", target: str = "", detail: str = ""
) -> None:
    """Write one entry. Failing to write must never break the action being recorded, so problems only reach the log."""
    try:
        who = user or actor_of(request)
        ip = client_ip(request, get_settings().trusted_networks) if request is not None else ""
        with session_scope() as db:
            db.add(AuditEntry(
                user_id=who.id if who else None, user_email=_clip(who.email if who else (email or "sistema"), 255),
                action=action, target=_clip(target, 200), detail=_clip(detail, MAX_DETAIL), ip=_clip(ip, 64),
            ))
    except Exception:
        log.exception("could not write audit entry %s", action)


def _filters(action: str | None, q: str | None) -> list:
    conditions: list[ColumnElement[bool]] = []
    if action:
        conditions.append(AuditEntry.action.like(action.replace("%", "").replace("_", "") + "%"))
    term = (q or "").strip()
    if term:
        like = "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        conditions.append(or_(*(col.ilike(like, escape="\\") for col in
                                (AuditEntry.user_email, AuditEntry.target, AuditEntry.detail, AuditEntry.action, AuditEntry.ip))))
    return conditions


def entry_dict(row: AuditEntry) -> dict:
    return {"id": row.id, "at": row.at.isoformat(), "user": row.user_email, "action": row.action, "target": row.target,
            "detail": row.detail, "ip": row.ip}


def listing(limit: int, offset: int, action: str | None = None, q: str | None = None) -> tuple[list[dict], int]:
    conditions = _filters(action, q)
    with session_scope() as db:
        total = db.scalar(select(func.count()).select_from(AuditEntry).where(*conditions)) or 0
        rows = db.scalars(select(AuditEntry).where(*conditions).order_by(AuditEntry.id.desc()).limit(limit).offset(offset))
        return [entry_dict(r) for r in rows], total


def prune(days: int = RETENTION_DAYS) -> int:
    with session_scope() as db:
        return affected(db.execute(delete(AuditEntry).where(AuditEntry.at < utcnow() - timedelta(days=days))))
