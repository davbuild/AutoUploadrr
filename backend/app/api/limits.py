"""Per-route request limits, for the endpoints that are expensive, guard a secret, or call a service with its own quota."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import HTTPException, Request, status

from app.clientip import client_ip
from app.config import get_settings


def too_many(wait: int) -> HTTPException:
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, f"Demasiadas peticiones seguidas. Espera {wait} s e inténtalo de nuevo.",
                         headers={"Retry-After": str(wait)})


def limited(name: str, limit: int, per: float) -> Callable[[Request], None]:
    """A dependency: at most `limit` calls per `per` seconds to this route, counted for the signed-in person (their address if
    nobody is signed in yet). Declare it AFTER the authentication dependency so the person is known when it runs."""

    def check(request: Request) -> None:
        actor = getattr(request.state, "actor", None)
        who = f"u{actor.id}" if actor is not None else client_ip(request, get_settings().trusted_networks)
        wait = request.app.state.limiter.hit(f"{name}:{who}", limit, per)
        if wait:
            raise too_many(wait)

    return check
