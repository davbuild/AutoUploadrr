"""The real address of a request, for the login attempt limit.

Behind a reverse proxy every connection comes from the proxy, so the limit would count all users as one. A proxy sends
the original address in ``X-Forwarded-For``, but anyone can send that header too: it is believed only when the direct peer
is one of the configured trusted proxies, and read from the right (each proxy appends the address it saw) up to the first
hop that is not trusted. A request that does not come through a trusted proxy is always identified by its own peer.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from ipaddress import IPv4Network, IPv6Network

from fastapi import Request

Network = IPv4Network | IPv6Network


def parse_networks(values: Iterable[str]) -> list[Network]:
    """Addresses or CIDR blocks as networks. Raises ValueError on anything else."""
    networks = []
    for value in values:
        try:
            networks.append(ipaddress.ip_network(value.strip(), strict=False))
        except ValueError as exc:
            raise ValueError(f"{value!r} no es una dirección IP ni un rango CIDR") from exc
    return networks


def _address(text: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        ip = ipaddress.ip_address(text.strip())
    except ValueError:
        return None
    return ip.ipv4_mapped if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped else ip


def _trusted(ip, networks: list[Network]) -> bool:
    return any(ip.version == net.version and ip in net for net in networks)


def client_ip(request: Request, trusted: list[Network]) -> str:
    peer = request.client.host if request.client else "unknown"
    if not trusted:
        return peer
    peer_ip = _address(peer)
    if peer_ip is None or not _trusted(peer_ip, trusted):
        return peer                                         # not one of our proxies: its headers are just text
    hops = [h for header in request.headers.getlist("x-forwarded-for") for h in header.split(",")]
    for hop in reversed(hops):
        ip = _address(hop)
        if ip is None:
            return peer                                     # garbage in the chain: do not guess
        if not _trusted(ip, trusted):
            return str(ip)
    return str(_address(hops[0])) if hops else peer         # every hop was one of ours: the leftmost is the origin


def is_secure(request: Request, trusted: list[Network]) -> bool:
    """Whether the browser reached us over HTTPS: directly, or through one of our trusted proxies that says so."""
    if request.url.scheme == "https":
        return True
    peer = request.client.host if request.client else ""
    peer_ip = _address(peer)
    if peer_ip is None or not trusted or not _trusted(peer_ip, trusted):
        return False
    return request.headers.get("x-forwarded-proto", "").split(",")[-1].strip().lower() == "https"
