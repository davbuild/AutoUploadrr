import asyncio
import re
import socket
from http.cookiejar import DefaultCookiePolicy

import bcrypt
import pytest
from fastapi.testclient import TestClient

from app.arr import ArrClient
from app.config import Settings, get_settings
from app.main import create_app

_real_getaddrinfo = socket.getaddrinfo
_real_gensalt = bcrypt.gensalt


@pytest.fixture(autouse=True)
def cheap_password_hashing(monkeypatch):
    """bcrypt at its real cost takes ~0.2 s per password on a developer machine and seconds on a small CI runner, and almost every test creates
    the first admin and logs in. The cheapest cost keeps the code path the same (a hash, a salt, a check) without that wait."""
    monkeypatch.setattr(bcrypt, "gensalt", lambda *args, **kwargs: _real_gensalt(rounds=4))


@pytest.fixture(autouse=True)
def no_preset_settings(monkeypatch):
    """Tests start with no trackers and add the ones they need; test_presets.py turns this back on."""
    monkeypatch.setenv("AUR_SEED_DEFAULTS", "false")


@pytest.fixture(autouse=True)
def offline_dns(monkeypatch):
    """Names never reach a real resolver: a runner without DNS would make every URL check wait for a timeout. IP literals and localhost
    still resolve for real, so the private-address checks are exercised."""
    def fake(host, port, *args, **kwargs):
        if host in ("localhost", None) or re.fullmatch(r"[0-9a-fA-F:.]+", str(host)):
            return _real_getaddrinfo(host, port, *args, **kwargs)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port or 443))]

    monkeypatch.setattr("app.guards.socket.getaddrinfo", fake)


_real_connect = socket.socket.connect


@pytest.fixture(autouse=True)
def fresh_provider_cache():
    """TMDb streaming answers are cached for hours; tests reuse the same ids with different answers."""
    from app.uploader.tmdb import _PROVIDER_CACHE
    _PROVIDER_CACHE.clear()


@pytest.fixture(autouse=True)
def no_outbound_network(monkeypatch):
    """A test never talks to the real network. Without this a test that forgot to mock a tracker or an image host waited for a connection
    timeout (15 s each on a developer machine, far more on a runner without internet) and passed only because the failure was expected.
    Loopback and unix sockets still work."""
    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) else None
        if host is not None and not (str(host).startswith("127.") or host in ("::1", "localhost")):
            raise ConnectionRefusedError(f"the tests may not reach {host}")
        return _real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)

    # asyncio connects through the event loop (on Windows without ever calling socket.connect), so it is guarded there as well
    real_create = asyncio.BaseEventLoop.create_connection

    async def create_connection(self, protocol_factory, host=None, port=None, **kwargs):
        if host is not None and not (str(host).startswith("127.") or host in ("::1", "localhost")):
            raise ConnectionRefusedError(f"the tests may not reach {host}")
        return await real_create(self, protocol_factory, host, port, **kwargs)

    monkeypatch.setattr(asyncio.BaseEventLoop, "create_connection", create_connection)


ADMIN = {"email": "admin@example.com", "password": "correct-horse-battery"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUR_BOOTSTRAP_ADMIN_EMAIL", ADMIN["email"])
    monkeypatch.setenv("AUR_BOOTSTRAP_ADMIN_PASSWORD", ADMIN["password"])
    monkeypatch.setenv("AUR_WORKERS", "1")
    get_settings.cache_clear()
    with TestClient(create_app(Settings())) as c:
        # The panel logs in with a cookie, and a test client would keep it and sign every later request in. Most tests are about
        # explicit credentials (a header, or none at all), so the jar stays empty; tests of the cookie use the `browser` fixture.
        c.cookies.jar.set_policy(DefaultCookiePolicy(allowed_domains=[]))
        yield c
    get_settings.cache_clear()


@pytest.fixture
def admin_headers(client):
    token = client.post("/api/auth/login", json=ADMIN).json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def browser(tmp_path, monkeypatch):
    """A client that behaves like a browser: it keeps cookies and sends what a cookie session gets (no Authorization header)."""
    monkeypatch.setenv("AUR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUR_BOOTSTRAP_ADMIN_EMAIL", ADMIN["email"])
    monkeypatch.setenv("AUR_BOOTSTRAP_ADMIN_PASSWORD", ADMIN["password"])
    monkeypatch.setenv("AUR_WORKERS", "1")
    get_settings.cache_clear()
    with TestClient(create_app(Settings())) as c:
        yield c
    get_settings.cache_clear()


async def _noop(self, item_id):
    return None


@pytest.fixture(autouse=True)
def _no_arr_tag_lookup(monkeypatch):
    """Most Radarr/Sonarr tests are about something else: the tag lookup would be an unmocked request (test_arr.py tests the real one)."""
    async def none(self):
        return []
    monkeypatch.setattr(ArrClient, "_tag_ids", none)
    monkeypatch.setattr(ArrClient, "_set_group", _noop)
