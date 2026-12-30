"""The browser session cookie and the protections that come with using one.

The panel keeps its login in an HttpOnly cookie, so a script injected into the page cannot read it (a token in
localStorage can be stolen by any script). A cookie is sent by the browser on its own, which is what CSRF abuses, so a request
authenticated by the cookie must also (1) be a same-site request (SameSite=Strict) and (2) carry a custom header that a
foreign page cannot add without a CORS preflight the server never grants. Programs using Authorization or an API token send
no cookie and are not affected.
"""

from __future__ import annotations

import json
from urllib.parse import urlsplit

from fastapi import Request, Response

from app.clientip import client_ip, is_secure
from app.config import get_settings

COOKIE = "aur_session"
CSRF_HEADER = "x-aur-csrf"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def set_cookie(response: Response, request: Request, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        COOKIE, token, max_age=settings.token_ttl_minutes * 60, httponly=True, samesite="strict",
        secure=is_secure(request, settings.trusted_networks), path="/",
    )


def clear_cookie(response: Response, request: Request) -> None:
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict", secure=is_secure(request, get_settings().trusted_networks))


def csrf_problem(request: Request) -> str | None:
    """Why a cookie-authenticated request must be refused, or None when it may go ahead."""
    if request.method in SAFE_METHODS:
        return None
    if request.headers.get(CSRF_HEADER) != "1":
        return "Petición rechazada: falta la cabecera de protección CSRF. Recarga el panel."
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host", ""):
        return "Petición rechazada: viene de otro sitio."
    return None


def security_headers(secure: bool) -> dict[str, str]:
    headers = {
        # everything from this origin; images may come from TMDb and the image hosts; inline styles are React's style attributes
        "Content-Security-Policy": ("default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; "
                                    "script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
                                    "form-action 'self'; frame-ancestors 'none'"),
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "same-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
        "Cross-Origin-Opener-Policy": "same-origin",
    }
    if secure:
        headers["Strict-Transport-Security"] = "max-age=15552000"        # six months; not includeSubDomains, which is the owner's call
    return headers


class SecurityHeadersMiddleware:
    """Adds the headers above to every response. Written as plain ASGI (not BaseHTTPMiddleware) so streaming answers, such as the
    live job log, and request bodies read in chunks, such as browser uploads, pass through untouched."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                present = {name.lower() for name, _ in message.get("headers", [])}
                extra = [(k.lower().encode(), v.encode()) for k, v in security_headers(is_secure(request, get_settings().trusted_networks)).items()
                         if k.lower().encode() not in present]
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        await self.app(scope, receive, send_with_headers)


class RateLimitMiddleware:
    """A ceiling on how many API requests one address can make per minute, so a runaway script or a flood cannot starve the panel.

    Generous on purpose (the panel itself polls): it exists to stop abuse, not to shape normal use. The health check and the live
    job log, which is one long request, are not counted. Plain ASGI, like the security headers, so streaming is untouched."""

    EXEMPT = ("/api/health",)

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/api/") and scope["path"] not in self.EXEMPT and not scope["path"].endswith("/stream"):
            settings = get_settings()
            limiter = scope["app"].state.limiter
            request = Request(scope)
            wait = limiter.hit(f"ip:{client_ip(request, settings.trusted_networks)}", settings.rate_limit_per_minute, 60)
            if wait:
                body = json.dumps({"detail": f"Demasiadas peticiones desde tu dirección. Espera {wait} s."}).encode()
                await send({"type": "http.response.start", "status": 429, "headers": [
                    (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), (b"retry-after", str(wait).encode())]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)
