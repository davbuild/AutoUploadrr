"""Web Push: notifications on this device while the panel is closed.

The browser hands us a subscription (an address at its vendor's push service plus two keys). We keep it, and to notify we send an encrypted
message to that address, signed with our own VAPID key. Nothing readable passes through the vendor. The server never contacts an address
the user typed: only hosts of the known push services are accepted, and they must resolve to public addresses.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid
from pywebpush import WebPushException, webpush
from sqlalchemy import delete, select

from app import jobs
from app.db import affected, session_scope
from app.guards import InvalidSource, validate_url
from app.orm import KV, PushSubscription, Role, User
from app.security import decrypt_json, encrypt_json

log = logging.getLogger(__name__)

VAPID_KEY = "push_vapid"
MAX_PER_USER = 20
CONTACT = "mailto:admin@autouploadrr.invalid"          # the push services want a contact; there is no real address to give
# Hosts of the push services the browsers use (Chrome/Edge/Brave: FCM, Firefox: Mozilla, Edge also WNS, Safari: Apple).
ALLOWED_HOSTS = ("fcm.googleapis.com", "push.services.mozilla.com", "notify.windows.com", "push.apple.com", "web.push.apple.com")


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _vapid_pem() -> str:
    """The signing key, made on first use and kept encrypted like every other secret (so key rotation covers it)."""
    with session_scope() as db:
        row = db.get(KV, VAPID_KEY)
        if row is not None:
            return str(decrypt_json(row.value))
        key = ec.generate_private_key(ec.SECP256R1())
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
        db.add(KV(key=VAPID_KEY, value=encrypt_json(pem)))
        return pem


def public_key() -> str:
    """What the browser needs to subscribe (`applicationServerKey`): the public half as an unpadded URL-safe base64 point."""
    key = serialization.load_pem_private_key(_vapid_pem().encode(), password=None)
    assert isinstance(key, ec.EllipticCurvePrivateKey)
    raw = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return _b64url(raw)


def check_endpoint(endpoint: str) -> str:
    parts = urlsplit(endpoint.strip())
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS):
        raise InvalidSource("Esa dirección no es la de un servicio de notificaciones conocido")
    return validate_url(endpoint)


def subscribe(user_id: int, endpoint: str, p256dh: str, auth: str, agent: str = "") -> bool:
    """Remember a browser. Returns False when the user already has too many. The same endpoint again just moves to the latest user."""
    with session_scope() as db:
        row = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
        if row is None:
            mine = len(db.scalars(select(PushSubscription.id).where(PushSubscription.user_id == user_id)).all())
            if mine >= MAX_PER_USER:
                return False
            db.add(PushSubscription(user_id=user_id, endpoint=endpoint, p256dh=p256dh, auth=auth, agent=agent[:200]))
        else:
            row.user_id, row.p256dh, row.auth, row.agent = user_id, p256dh, auth, agent[:200]
        return True


def unsubscribe(user_id: int, endpoint: str) -> bool:
    with session_scope() as db:
        return affected(db.execute(delete(PushSubscription).where(PushSubscription.user_id == user_id, PushSubscription.endpoint == endpoint))) > 0


def devices(user_id: int) -> list[dict]:
    with session_scope() as db:
        rows = db.scalars(select(PushSubscription).where(PushSubscription.user_id == user_id).order_by(PushSubscription.id)).all()
        return [{"id": r.id, "agent": r.agent, "created_at": r.created_at.isoformat(), "endpoint": r.endpoint} for r in rows]


def _targets(user_ids: set[int]) -> list[tuple[int, str, str, str]]:
    with session_scope() as db:
        rows = db.scalars(select(PushSubscription).where(PushSubscription.user_id.in_(user_ids))).all()
        return [(r.id, r.endpoint, r.p256dh, r.auth) for r in rows]


def _send_one(endpoint: str, p256dh: str, auth: str, data: str) -> int | None:
    """Blocking; run in a thread. Returns the HTTP status when the push service refused, None when it accepted."""
    try:
        webpush({"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}}, data, vapid_private_key=Vapid.from_pem(_vapid_pem().encode()),
                vapid_claims={"sub": CONTACT}, ttl=24 * 3600, timeout=10)
        return None
    except WebPushException as exc:
        return exc.response.status_code if exc.response is not None else 0
    except Exception:                                   # a bad key or a network failure: not the subscription's fault
        log.warning("web push failed to send")
        return 0


async def send(user_ids: set[int], payload: dict) -> dict:
    """Push to every browser of these users. Subscriptions the push service says are gone (404/410) are forgotten."""
    sent = failed = 0
    gone: list[int] = []
    data = json.dumps(payload, ensure_ascii=False)
    for sub_id, endpoint, p256dh, auth in _targets(user_ids):
        try:
            check_endpoint(endpoint)
        except InvalidSource:
            failed += 1
            continue
        status = await asyncio.to_thread(_send_one, endpoint, p256dh, auth, data)
        if status is None:
            sent += 1
        else:
            failed += 1
            if status in (404, 410):
                gone.append(sub_id)
    if gone:
        with session_scope() as db:
            db.execute(delete(PushSubscription).where(PushSubscription.id.in_(gone)))
    return {"sent": sent, "failed": failed, "removed": len(gone)}


def recipients(job_owner: int | None) -> set[int]:
    """The person who made the job and every administrator (who can see all jobs)."""
    with session_scope() as db:
        ids = set(db.scalars(select(User.id).where(User.role == Role.ADMIN.value)).all())
    if job_owner is not None:
        ids.add(job_owner)
    return ids


def payload(kind: str, job: dict, detail: dict | None = None) -> dict:
    detail = detail or {}
    meta = (job.get("release") or {}).get("meta") or {}
    title = meta.get("title") or job.get("source", "")
    if meta.get("year"):
        title = f"{title} ({meta['year']})"
    heading = {"review": "Listo para revisar", "done": "Trabajo completado", "failed": "Trabajo fallido"}.get(kind, "AutoUploadrr")
    body = title if kind != "failed" else f"{title}: {str(detail.get('error') or job.get('error') or '')[:120]}"
    return {"title": heading, "body": str(body)[:200], "url": f"/jobs/{int(job['id'])}", "tag": f"job-{int(job['id'])}-{kind}"}


async def notify_job(job_id: int, kind: str, detail: dict | None = None) -> None:
    job = jobs.get_job(job_id)
    if job is None:
        return
    wanted = recipients(job.created_by)
    if not _targets(wanted):
        return
    await send(wanted, payload(kind, jobs.job_to_dict(job), detail))
