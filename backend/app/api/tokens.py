from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app import apitokens, audit
from app.api.deps import session_user
from app.api.limits import limited
from app.orm import User

router = APIRouter(prefix="/api/tokens", tags=["tokens"])


class NewToken(BaseModel):
    name: str = Field(min_length=1, max_length=60)


@router.get("")
def my_tokens(user: User = Depends(session_user)) -> list[dict]:
    return apitokens.listing(user.id)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_token(body: NewToken, request: Request, user: User = Depends(session_user),
                 _rate: None = Depends(limited("token-create", 40, 3600))) -> dict:
    """Make a token. It is in this response and nowhere else: only a digest is kept."""
    if apitokens.count(user.id) >= apitokens.MAX_PER_USER:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Máximo {apitokens.MAX_PER_USER} tokens por cuenta: borra alguno")
    info, token = apitokens.create(user.id, body.name.strip())
    audit.record("token.create", request=request, target=body.name.strip())
    return {**info, "token": token}


@router.delete("/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_token(token_id: int, request: Request, user: User = Depends(session_user)) -> None:
    if not apitokens.revoke(user.id, token_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe ese token")
    audit.record("token.revoke", request=request, target=f"#{token_id}")
