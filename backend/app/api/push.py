from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app import audit, push
from app.api.deps import session_user
from app.api.limits import limited
from app.guards import InvalidSource
from app.orm import User

router = APIRouter(prefix="/api/push", tags=["push"])


class Keys(BaseModel):
    p256dh: str = Field(min_length=20, max_length=200)
    auth: str = Field(min_length=8, max_length=100)


class Subscription(BaseModel):
    endpoint: str = Field(min_length=10, max_length=1000)
    keys: Keys


class Endpoint(BaseModel):
    endpoint: str = Field(min_length=10, max_length=1000)


@router.get("/key")
def key(_: User = Depends(session_user)) -> dict:
    """The public VAPID key the browser subscribes with."""
    return {"key": push.public_key()}


@router.get("/devices")
def my_devices(user: User = Depends(session_user)) -> list[dict]:
    return push.devices(user.id)


@router.post("/subscribe", status_code=status.HTTP_204_NO_CONTENT)
def subscribe(body: Subscription, request: Request, user: User = Depends(session_user),
              _rate: None = Depends(limited("push-subscribe", 30, 3600))) -> None:
    try:
        endpoint = push.check_endpoint(body.endpoint)
    except InvalidSource as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if not push.subscribe(user.id, endpoint, body.keys.p256dh, body.keys.auth, request.headers.get("user-agent", "")):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Ya hay {push.MAX_PER_USER} dispositivos con avisos; quita alguno antes")
    audit.record("push.subscribe", request=request)


@router.post("/unsubscribe", status_code=status.HTTP_204_NO_CONTENT)
def unsubscribe(body: Endpoint, request: Request, user: User = Depends(session_user)) -> None:
    if push.unsubscribe(user.id, body.endpoint):
        audit.record("push.unsubscribe", request=request)


@router.post("/test")
async def test(user: User = Depends(session_user), _rate: None = Depends(limited("push-test", 10, 3600))) -> dict:
    """Send a notification to your own devices to check that it arrives."""
    result = await push.send({user.id}, {"title": "AutoUploadrr", "body": "Los avisos funcionan en este dispositivo.", "url": "/", "tag": "test"})
    if result["sent"] == 0 and result["failed"] == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No tienes ningún dispositivo con avisos")
    return result
