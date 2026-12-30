import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.ratelimit import RateLimiter
from tests.conftest import ADMIN

# ---- the limiter itself -------------------------------------------------------------------------------------------


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_hits_are_allowed_up_to_the_limit_then_told_how_long_to_wait():
    clock = Clock()
    limiter = RateLimiter(clock)
    assert [limiter.hit("k", 3, 60) for _ in range(3)] == [0, 0, 0]
    clock.now += 10
    assert limiter.hit("k", 3, 60) == 51                      # the oldest hit leaves the window in 50 s (+1 rounding up)
    clock.now += 51
    assert limiter.hit("k", 3, 60) == 0                       # and then there is room again


def test_a_refused_request_does_not_extend_the_wait():
    clock = Clock()
    limiter = RateLimiter(clock)
    for _ in range(2):
        limiter.hit("k", 2, 60)
    waits = []
    for _ in range(5):
        clock.now += 1
        waits.append(limiter.hit("k", 2, 60))
    assert waits == [60, 59, 58, 57, 56]                       # keeps counting down: hammering does not postpone it


def test_keys_are_independent_and_a_zero_limit_means_no_limit():
    limiter = RateLimiter(Clock())
    assert limiter.hit("a", 1, 60) == 0 and limiter.hit("a", 1, 60) > 0
    assert limiter.hit("b", 1, 60) == 0
    assert all(limiter.hit("free", 0, 60) == 0 for _ in range(1000))


def test_the_table_cannot_grow_without_bound():
    clock = Clock()
    limiter = RateLimiter(clock)
    limiter.MAX_KEYS = 100
    for n in range(100):
        limiter.hit(f"old{n}", 5, 60)
    clock.now += 120                                           # all of them idle by now
    limiter.hit("new", 5, 60)
    assert len(limiter._hits) <= 2
    busy = RateLimiter(Clock())
    busy.MAX_KEYS = 10
    for n in range(50):
        busy.hit(f"busy{n}", 5, 3600)                           # nothing is idle: the oldest half goes, nobody is refused
        assert len(busy._hits) <= 11


# ---- the ceiling for one address ---------------------------------------------------------------------------------

def test_one_address_cannot_exceed_the_ceiling_but_others_and_the_health_check_are_unaffected(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_per_minute", 5)
    flooder = TestClient(client.app, client=("203.0.113.5", 4000))
    other = TestClient(client.app, client=("203.0.113.6", 4000))
    statuses = [flooder.get("/api/jobs").status_code for _ in range(8)]
    assert statuses == [401] * 5 + [429] * 3
    blocked = flooder.get("/api/jobs")
    assert blocked.json()["detail"].startswith("Demasiadas peticiones desde tu dirección") and int(blocked.headers["retry-after"]) > 0
    assert "content-security-policy" in blocked.headers                          # still carries the security headers
    assert other.get("/api/jobs").status_code == 401
    assert all(flooder.get("/api/health").status_code == 200 for _ in range(20))


def test_the_ceiling_can_be_switched_off(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_per_minute", 0)
    assert all(client.get("/api/jobs").status_code == 401 for _ in range(60))


def test_behind_a_trusted_proxy_each_visitor_has_their_own_ceiling(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_per_minute", 3)
    monkeypatch.setattr(get_settings(), "trusted_proxies", ["172.18.0.0/16"])
    proxy = TestClient(client.app, client=("172.18.0.2", 5000))
    codes = [proxy.get("/api/jobs", headers={"X-Forwarded-For": "198.51.100.1"}).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 429, 429]
    assert proxy.get("/api/jobs", headers={"X-Forwarded-For": "198.51.100.2"}).status_code == 401


def test_the_live_log_is_not_counted(client, admin_headers, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_per_minute", 2)
    for _ in range(10):
        assert client.get("/api/jobs/1/stream", headers=admin_headers).status_code != 429


# ---- routes that guard something ----------------------------------------------------------------------------------

def _hammer(call, allowed):
    codes = [call().status_code for _ in range(allowed + 2)]
    assert 429 not in codes[:allowed] and codes[allowed:] == [429, 429], codes
    return call()


def test_password_guessing_with_a_stolen_session_is_slowed(client, admin_headers):
    def wrong():
        return client.post("/api/auth/password", headers=admin_headers, json={"current_password": "not-the-password", "new_password": "another-long-password-2"})

    blocked = _hammer(wrong, 10)
    assert blocked.json()["detail"].startswith("Demasiadas peticiones seguidas") and int(blocked.headers["retry-after"]) > 0


def test_second_factor_guessing_to_switch_it_off_is_slowed(client, admin_headers):
    def wrong():
        return client.post("/api/auth/2fa/disable", headers=admin_headers, json={"password": "x", "code": "000000"})

    _hammer(wrong, 10)


def test_expensive_and_external_calls_have_their_own_ceilings(client, admin_headers):
    _hammer(lambda: client.post("/api/settings/diagnostics", headers=admin_headers), 6)


def test_key_rotation_is_limited_even_when_the_password_is_wrong(client, admin_headers):
    _hammer(lambda: client.post("/api/settings/rotate-key", headers=admin_headers, json={"password": "wrong-password-123"}), 5)


def test_limits_are_per_person_not_shared(client, admin_headers):
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    user = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]}
    def call(h):
        return client.post("/api/auth/password", headers=h, json={"current_password": "nope-nope-nope", "new_password": "another-long-password-2"})

    for _ in range(10):
        call(admin_headers)
    assert call(admin_headers).status_code == 429
    assert call(user).status_code == 403                                           # reaches the real check: a different person has a fresh count


def test_a_limited_route_stays_usable_in_normal_use(client, admin_headers):
    for _ in range(3):
        assert client.get("/api/stats/overview", headers=admin_headers).status_code == 200
        assert client.post("/api/settings/diagnostics", headers=admin_headers).status_code == 200


def test_the_login_lockout_still_works_on_its_own(client):
    from app.api import auth as auth_api

    auth_api.limiter._failures.clear()
    for _ in range(5):
        client.post("/api/auth/login", json={"email": ADMIN["email"], "password": "wrong-password-123"})
    assert client.post("/api/auth/login", json={"email": ADMIN["email"], "password": "wrong-password-123"}).status_code == 429
    auth_api.limiter._failures.clear()


@pytest.mark.parametrize("path", ["/api/duplicates/lookup", "/api/tmdb/search?q=ab", "/api/tokens"])
def test_other_limited_routes_are_wired(client, admin_headers, path):
    # the first call is refused for other reasons (no tracker, no TMDb key...) but must pass through the limiter without error
    method = client.get if "search" in path else client.post
    kwargs = {} if "search" in path else {"json": {"tmdb_id": 1, "trackers": ["X"]} if "lookup" in path else {"name": "n"}}
    assert method(path, headers=admin_headers, **kwargs).status_code != 429
