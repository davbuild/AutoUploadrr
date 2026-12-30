from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, update

from app import audit, session, sessions, totp
from app.api.deps import admin_user, current_user
from app.api.limits import limited
from app.clientip import client_ip
from app.config import get_settings
from app.db import affected, session_scope
from app.orm import Role, User
from app.ratelimit import LoginLimiter
from app.security import create_token, decode_token, decrypt_json, encrypt_json, hash_password, verify_password

router = APIRouter(prefix="/api", tags=["auth"])

# Verified against when the email is unknown, so login timing does not reveal valid emails.
_DUMMY_HASH = hash_password("not-a-real-password")
limiter = LoginLimiter()


class LoginBody(BaseModel):
    email: str
    password: str
    code: str | None = Field(default=None, max_length=32)      # 6-digit code from the authenticator app, or a recovery code


class NewUser(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    role: Role = Role.USER


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=10, max_length=128)


class PasswordReset(BaseModel):
    new_password: str = Field(min_length=10, max_length=128)


class CodeBody(BaseModel):
    code: str = Field(min_length=1, max_length=32)


class DisableBody(BaseModel):
    password: str
    code: str = Field(min_length=1, max_length=32)


def _user_dict(user: User) -> dict:
    return {"id": user.id, "email": user.email, "role": user.role, "two_factor": bool(user.totp_enabled)}


def _accept_second_factor(user: User, code: str) -> str | None:
    """'code' or 'recovery' when `code` is a valid second factor for this user (and is now used up), else None."""
    if not user.totp_enabled or not user.totp_secret:
        return None
    secret = str(decrypt_json(user.totp_secret))
    step = totp.verify(secret, code, user.totp_last_step)
    if step is not None:
        with session_scope() as db:
            # compare-and-set: of two requests racing with the same code, only one moves the step forward
            moved = affected(db.execute(update(User).where(User.id == user.id, User.totp_last_step < step).values(totp_last_step=step)))
        return "code" if moved else None
    remaining = totp.use_recovery(list(user.recovery_codes or []), code)
    if remaining is None:
        return None
    with session_scope() as db:
        db.get_one(User, user.id).recovery_codes = remaining
    return "recovery"


@router.post("/auth/login")
def login(body: LoginBody, request: Request, response: Response) -> dict:
    address = client_ip(request, get_settings().trusted_networks)
    wait = limiter.retry_after(address, body.email)
    if wait:
        audit.record("login.locked", request=request, email=body.email[:255], detail=f"bloqueado {wait} s")
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Demasiados intentos fallidos. Inténtalo más tarde.",
                            headers={"Retry-After": str(wait)})
    with session_scope() as db:
        user = db.scalar(select(User).where(User.email == body.email.lower()))
    ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if not user or not ok:
        limiter.failed(address, body.email)
        audit.record("login.failed", request=request, email=body.email[:255])
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Correo o contraseña incorrectos")
    used = None
    if user.totp_enabled:
        if not body.code:
            return {"two_factor_required": True}          # the password was right; ask for the code before handing out a token
        used = _accept_second_factor(user, body.code)
        if used is None:
            limiter.failed(address, body.email)           # guessing codes counts like guessing passwords
            audit.record("login.code_failed", request=request, user=user)
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Código de verificación incorrecto")
    limiter.succeeded(address, body.email)
    audit.record("login.ok", request=request, user=user, detail="con código de recuperación" if used == "recovery" else "")
    token = create_token(user.id, user.role, user.password_hash, sessions.create(request, user.id))
    session.set_cookie(response, request, token)        # the panel lives on this cookie; the token in the body is for scripts
    return {"token": token, "user": _user_dict(user)}


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response) -> None:
    """End this login: its session is deleted (so its token stops working everywhere) and the cookie removed."""
    claims = decode_token(request.cookies.get(session.COOKIE) or _bearer(request))
    if claims and claims.get("jti"):
        sessions.revoke(int(claims["sub"]), claims["jti"])
    session.clear_cookie(response, request)


def _bearer(request: Request) -> str:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


@router.get("/auth/me")
def me(user: User = Depends(current_user)) -> dict:
    return _user_dict(user)


@router.post("/auth/password")
def change_password(body: PasswordChange, request: Request, response: Response, user: User = Depends(current_user),
                    _rate: None = Depends(limited("password", 10, 3600))) -> dict:
    """Change your own password. Other sessions end; this one gets a fresh token."""
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "La contraseña actual no es correcta")
    if body.new_password == body.current_password:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "La contraseña nueva debe ser distinta de la actual")
    new_hash = hash_password(body.new_password)
    with session_scope() as db:
        db.get_one(User, user.id).password_hash = new_hash
    audit.record("password.change", request=request)
    sessions.revoke_all(user.id)                          # every other login ends; this one gets a fresh session below
    token = create_token(user.id, user.role, new_hash, sessions.create(request, user.id))
    session.set_cookie(response, request, token)        # the old cookie stopped working with the old password
    return {"token": token}


# ---- two-factor ---------------------------------------------------------------------------------------------------

@router.get("/auth/2fa")
def two_factor_status(user: User = Depends(current_user)) -> dict:
    return {"enabled": bool(user.totp_enabled), "recovery_left": len(user.recovery_codes or []) if user.totp_enabled else 0}


@router.post("/auth/2fa/setup")
def two_factor_setup(request: Request, user: User = Depends(current_user)) -> dict:
    """Start enrolling an authenticator app: makes a secret that does nothing until a code from the app confirms it."""
    if user.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "El doble factor ya está activado; desactívalo antes de crear otro")
    secret = totp.new_secret()
    with session_scope() as db:
        db.get_one(User, user.id).totp_secret = encrypt_json(secret)
    uri = totp.otpauth_uri(secret, user.email)
    return {"secret": secret, "uri": uri, "qr": totp.qr_data_uri(uri)}


@router.post("/auth/2fa/enable")
def two_factor_enable(body: CodeBody, request: Request, user: User = Depends(current_user),
                      _rate: None = Depends(limited("2fa-enable", 20, 3600))) -> dict:
    """Confirm with a code from the app. The recovery codes in the answer are shown once and kept only as digests."""
    if user.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "El doble factor ya está activado")
    if not user.totp_secret:
        raise HTTPException(status.HTTP_409_CONFLICT, "Empieza por crear la clave (setup)")
    step = totp.verify(str(decrypt_json(user.totp_secret)), body.code)
    if step is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Código incorrecto: comprueba la hora del móvil e inténtalo con el siguiente")
    codes = totp.new_recovery_codes()
    with session_scope() as db:
        row = db.get_one(User, user.id)
        row.totp_enabled, row.totp_last_step = True, step
        row.recovery_codes = [totp.hash_recovery(c) for c in codes]
    audit.record("2fa.enable", request=request)
    return {"recovery_codes": codes}


@router.post("/auth/2fa/disable")
def two_factor_disable(body: DisableBody, request: Request, user: User = Depends(current_user),
                       _rate: None = Depends(limited("2fa-disable", 10, 3600))) -> dict:
    """Turn it off. Needs the password and a current code (or a recovery code), so a stolen session cannot do it."""
    if not user.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "El doble factor no está activado")
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "La contraseña actual no es correcta")
    if _accept_second_factor(user, body.code) is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Código de verificación incorrecto")
    _clear_two_factor(user.id)
    audit.record("2fa.disable", request=request)
    return {"enabled": False}


def _clear_two_factor(user_id: int) -> None:
    with session_scope() as db:
        row = db.get_one(User, user_id)
        row.totp_secret, row.totp_enabled, row.totp_last_step, row.recovery_codes = None, False, 0, []


# ---- users (admin) -------------------------------------------------------------------------------------------------

@router.get("/users")
def list_users(_: User = Depends(admin_user)) -> list[dict]:
    with session_scope() as db:
        return [_user_dict(u) for u in db.scalars(select(User).order_by(User.id))]


@router.post("/users", status_code=status.HTTP_201_CREATED)
def create_user(body: NewUser, request: Request, _: User = Depends(admin_user)) -> dict:
    email = body.email.lower()
    with session_scope() as db:
        if db.scalar(select(User).where(User.email == email)):
            raise HTTPException(status.HTTP_409_CONFLICT, "Ese correo ya está registrado")
        user = User(email=email, password_hash=hash_password(body.password), role=body.role.value)
        db.add(user)
        db.flush()
        made = _user_dict(user)
    audit.record("user.create", request=request, target=email, detail=f"rol {body.role.value}")
    return made


@router.put("/users/{user_id}/password", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(user_id: int, body: PasswordReset, request: Request, _: User = Depends(admin_user)) -> None:
    """Admin sets a new password for someone (for example after they forget theirs)."""
    with session_scope() as db:
        user = db.get(User, user_id)
        if user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe ese usuario")
        user.password_hash = hash_password(body.new_password)
        email = user.email
    audit.record("user.password_reset", request=request, target=email)


@router.delete("/users/{user_id}/sessions")
def end_user_sessions(user_id: int, request: Request, admin: User = Depends(admin_user)) -> dict:
    """End every login of someone (a lost laptop, a suspicious sign-in). Your own are kept when it is you."""
    with session_scope() as db:
        user = db.get(User, user_id)
        if user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe ese usuario")
        email = user.email
    keep = getattr(request.state, "session_id", None) if user_id == admin.id else None
    ended = sessions.revoke_all(user_id, keep=keep)
    audit.record("session.revoke_all", request=request, target=email, detail=f"{ended} sesión(es)")
    return {"ended": ended}


@router.delete("/users/{user_id}/2fa", status_code=status.HTTP_204_NO_CONTENT)
def reset_two_factor(user_id: int, request: Request, _: User = Depends(admin_user)) -> None:
    """Admin removes someone's second factor (lost phone and no recovery codes). They can enrol again afterwards."""
    with session_scope() as db:
        user = db.get(User, user_id)
        if user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe ese usuario")
        email = user.email
    _clear_two_factor(user_id)
    audit.record("2fa.reset", request=request, target=email)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(user_id: int, request: Request, admin: User = Depends(admin_user)) -> None:
    if user_id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No puedes eliminar tu propia cuenta")
    with session_scope() as db:
        user = db.get(User, user_id)
        if user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe ese usuario")
        email = user.email
        db.delete(user)
    audit.record("user.delete", request=request, target=email)
