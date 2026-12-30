from __future__ import annotations

import base64
import binascii

from fastapi import Depends, HTTPException, Request, status

from app import apitokens, session, sessions
from app.db import session_scope
from app.orm import Role, User
from app.runner import JobRunner
from app.security import decode_token, password_fingerprint


def get_runner(request: Request) -> JobRunner:
    return request.app.state.runner


def _credential(request: Request) -> str | None:
    """What the caller presented: a Bearer token, the password of Basic auth (Sonarr and Radarr can only send that), or X-Api-Key."""
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    value = value.strip()
    if scheme.lower() == "bearer" and value:
        return value
    if scheme.lower() == "basic" and value:
        try:
            return base64.b64decode(value, validate=True).decode().partition(":")[2] or None
        except (binascii.Error, UnicodeDecodeError):
            return None
    if request.headers.get("x-api-key"):
        return request.headers["x-api-key"]
    cookie = request.cookies.get(session.COOKIE)         # the panel's own login; needs the CSRF check below
    request.state.via_cookie = bool(cookie)
    return cookie or None


def _refuse_cross_site(request: Request) -> None:
    if getattr(request.state, "via_cookie", False):
        problem = session.csrf_problem(request)
        if problem:
            raise HTTPException(status.HTTP_403_FORBIDDEN, problem)


def _session_user(credential: str | None, request: Request | None = None) -> User | None:
    claims = decode_token(credential) if credential else None
    if claims is None:
        return None
    if request is not None:
        request.state.session_id = claims.get("jti")          # which login this request belongs to ("this session" in the list)
    with session_scope() as db:
        user = db.get(User, int(claims["sub"]))
    if user is None or claims.get("pv") != password_fingerprint(user.password_hash):
        return None  # unknown user, or the password changed since this token was issued
    if not sessions.valid(claims.get("jti"), user.id):
        return None  # logged out, revoked or expired
    return user


def signed_in(request: Request) -> bool:
    """Whether the request carries a valid login (a password session, not an API token). Never raises, for pages that redirect instead."""
    credential = _credential(request)
    return bool(credential) and not credential.startswith(apitokens.PREFIX) and _session_user(credential, request) is not None  # type: ignore[union-attr]


def session_user(request: Request) -> User:
    """A person logged in with a password. API tokens do not count: they cannot mint more tokens or change accounts."""
    credential = _credential(request)
    if credential and credential.startswith(apitokens.PREFIX):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Este token de API solo sirve para crear y consultar trabajos")
    user = _session_user(credential, request)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No has iniciado sesión")
    _refuse_cross_site(request)
    request.state.actor = user
    return user


def current_user(request: Request) -> User:
    """A logged-in person, or an API token on one of the few routes tokens may use."""
    credential = _credential(request)
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "No has iniciado sesión")
    if credential is None:
        raise unauthorized
    if credential.startswith(apitokens.PREFIX):
        user = apitokens.authenticate(credential)
        if user is None:
            raise unauthorized
        if not apitokens.allowed(request.method, request.url.path):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Este token de API solo sirve para crear y consultar trabajos")
        request.state.actor = user
        return user
    user = _session_user(credential, request)
    if user is None:
        raise unauthorized
    _refuse_cross_site(request)
    request.state.actor = user
    return user


def admin_user(user: User = Depends(current_user)) -> User:
    if user.role != Role.ADMIN.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo para administradores")
    return user
