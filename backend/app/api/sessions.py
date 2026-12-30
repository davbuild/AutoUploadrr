from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app import audit, session, sessions
from app.api.deps import session_user
from app.orm import User

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


def _current(request: Request) -> str | None:
    return getattr(request.state, "session_id", None)


@router.get("")
def my_sessions(request: Request, user: User = Depends(session_user)) -> list[dict]:
    """Where you are signed in. The one you are using now is marked."""
    return sessions.listing(user.id, _current(request))


@router.delete("/others")
def end_other_sessions(request: Request, user: User = Depends(session_user)) -> dict:
    ended = sessions.revoke_all(user.id, keep=_current(request))
    audit.record("session.revoke_others", request=request, detail=f"{ended} sesión(es)")
    return {"ended": ended}


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def end_session(session_id: str, request: Request, response: Response, user: User = Depends(session_user)) -> None:
    if not sessions.revoke(user.id, session_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe esa sesión")
    audit.record("session.revoke", request=request, target=session_id[:8])
    if session_id == _current(request):
        session.clear_cookie(response, request)          # you ended the one you are in: this browser is signed out
