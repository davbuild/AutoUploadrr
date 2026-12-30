from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response

from app import audit
from app.api.deps import admin_user
from app.orm import User

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def entries(
    response: Response,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    action: str | None = Query(default=None, max_length=40, description="Start of the action name, e.g. login or job"),
    q: str | None = Query(default=None, max_length=100),
    _: User = Depends(admin_user),
) -> list[dict]:
    """Newest first. The total is in X-Total-Count."""
    items, total = audit.listing(limit, offset, action, q)
    response.headers["X-Total-Count"] = str(total)
    return items
