import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.requests import Request

from app.clientip import client_ip, parse_networks
from app.config import Settings, get_settings

PROXY = parse_networks(["172.18.0.0/16", "10.0.0.5"])


def _request(peer, *forwarded):
    headers = [(b"x-forwarded-for", value.encode()) for value in forwarded]
    return Request({"type": "http", "headers": headers, "client": (peer, 40000) if peer else None})


@pytest.mark.parametrize("peer, forwarded, expected", [
    ("172.18.0.3", ["203.0.113.9"], "203.0.113.9"),                              # behind our proxy: the visitor
    ("172.18.0.3", [], "172.18.0.3"),                                            # proxy without the header: the proxy
    ("10.0.0.5", ["203.0.113.9, 172.18.0.2"], "203.0.113.9"),                     # a second proxy of ours in the chain
    ("172.18.0.3", ["198.51.100.1, 203.0.113.9"], "203.0.113.9"),                # from the right: what our proxy saw, not what the visitor claimed
    ("172.18.0.3", ["198.51.100.1", "203.0.113.9"], "203.0.113.9"),              # two header lines count as one chain
    ("172.18.0.3", ["172.18.0.9, 10.0.0.5"], "172.18.0.9"),                      # every hop is ours: the leftmost
    ("172.18.0.3", ["::ffff:203.0.113.9"], "203.0.113.9"),                       # IPv4 in IPv6 clothes
    ("172.18.0.3", ["2001:db8::7"], "2001:db8::7"),
    ("172.18.0.3", ["not-an-address"], "172.18.0.3"),                            # garbage: do not guess
    ("172.18.0.3", ["203.0.113.9, garbage"], "172.18.0.3"),
    ("172.18.0.3", [""], "172.18.0.3"),
    # not one of our proxies: the header is just text anyone can send
    ("203.0.113.50", ["1.2.3.4"], "203.0.113.50"),
    ("172.19.0.1", ["1.2.3.4"], "172.19.0.1"),
    ("testclient", ["1.2.3.4"], "testclient"),
    (None, ["1.2.3.4"], "unknown"),
])
def test_which_address_is_believed(peer, forwarded, expected):
    assert client_ip(_request(peer, *forwarded), PROXY) == expected


def test_without_trusted_proxies_the_header_is_ignored():
    assert client_ip(_request("172.18.0.3", "1.2.3.4"), []) == "172.18.0.3"


def test_an_ipv6_proxy_network_does_not_match_ipv4_peers_or_the_other_way_round():
    six = parse_networks(["fd00::/8"])
    assert client_ip(_request("fd00::1", "203.0.113.9"), six) == "203.0.113.9"
    assert client_ip(_request("10.0.0.1", "203.0.113.9"), six) == "10.0.0.1"


@pytest.mark.parametrize("bad", ["proxy.example.com", "999.1.1.1", "10.0.0.0/33", ""])
def test_a_bad_proxy_setting_is_refused_at_startup(bad, monkeypatch):
    monkeypatch.setenv("AUR_TRUSTED_PROXIES", f'["{bad}"]')
    with pytest.raises(ValidationError):
        Settings()


def test_the_setting_reads_addresses_and_ranges(monkeypatch):
    monkeypatch.setenv("AUR_TRUSTED_PROXIES", '["172.18.0.0/16", "10.0.0.5"]')
    assert [str(n) for n in Settings().trusted_networks] == ["172.18.0.0/16", "10.0.0.5/32"]
    monkeypatch.delenv("AUR_TRUSTED_PROXIES")
    assert Settings().trusted_networks == []


# ---- the login limit end to end ----------------------------------------------------------------------------------

def _login(app, peer, forwarded, email):
    c = TestClient(app, client=(peer, 50000))              # not entered as a context: the app is already running under the `client` fixture, and starting it a second time breaks its shutdown
    return c.post("/api/auth/login", json={"email": email, "password": "wrong"}, headers={"X-Forwarded-For": forwarded}).status_code


def test_each_real_visitor_gets_their_own_attempts_behind_a_trusted_proxy(client, monkeypatch):
    from app.api import auth

    auth.limiter._failures.clear()
    monkeypatch.setattr(get_settings(), "trusted_proxies", ["172.18.0.0/16"])
    for n in range(20):                                              # one visitor fails 20 times with different emails
        assert _login(client.app, "172.18.0.2", "203.0.113.9", f"u{n}@example.com") == 401
    assert _login(client.app, "172.18.0.2", "203.0.113.9", "u99@example.com") == 429
    assert _login(client.app, "172.18.0.2", "203.0.113.10", "u99@example.com") == 401      # another visitor, same proxy: not blocked
    auth.limiter._failures.clear()


def test_without_trusting_the_proxy_a_spoofed_header_buys_nothing(client, monkeypatch):
    from app.api import auth

    auth.limiter._failures.clear()
    monkeypatch.setattr(get_settings(), "trusted_proxies", [])
    for n in range(20):                                              # rotating the claimed address every time
        assert _login(client.app, "198.51.100.7", f"203.0.113.{n}", f"u{n}@example.com") == 401
    assert _login(client.app, "198.51.100.7", "203.0.113.200", "u99@example.com") == 429
    auth.limiter._failures.clear()
