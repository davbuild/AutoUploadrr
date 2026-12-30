"""Input validation for user-supplied URLs and paths (SSRF and path traversal)."""

from __future__ import annotations

import ipaddress
import socket
from pathlib import Path
from urllib.parse import urlsplit


class InvalidSource(ValueError):
    pass


def _is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    return not (
        addr.is_private or addr.is_loopback or addr.is_link_local
        or addr.is_multicast or addr.is_reserved or addr.is_unspecified
    )


def validate_url(url: str, *, allow_private: bool = False) -> str:
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise InvalidSource("La URL debe ser http(s) y llevar un host")
    if parts.username or parts.password:
        raise InvalidSource("No se permiten URLs con usuario y contraseña incrustados")
    if not allow_private:
        try:
            infos = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
        except socket.gaierror as exc:
            raise InvalidSource(f"No se pudo resolver el host {parts.hostname!r}") from exc
        for info in infos:
            if not _is_public(str(info[4][0])):
                raise InvalidSource("La URL apunta a una dirección privada o reservada")
    return url.strip()


def validate_media_path(raw: str, roots: list[Path]) -> Path:
    """Resolve ``raw`` and require it to exist inside one of ``roots``."""
    try:
        path = Path(raw).resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise InvalidSource("La ruta no existe") from exc
    for root in roots:
        if path == root or root in path.parents:
            return path
    raise InvalidSource("La ruta está fuera de las carpetas de medios permitidas")
