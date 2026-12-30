import pytest

from tests.conftest import ADMIN

CSRF = {"X-AUR-CSRF": "1"}


def _login(client, **headers):
    return client.post("/api/auth/login", json=ADMIN, headers=headers)


def _set_cookie(response) -> str:
    return response.headers["set-cookie"]


# ---- the cookie ---------------------------------------------------------------------------------------------------

def test_login_sets_an_http_only_same_site_strict_cookie_and_still_returns_a_token_for_scripts(browser):
    out = _login(browser)
    cookie = _set_cookie(out)
    assert out.status_code == 200 and out.json()["token"]
    assert cookie.startswith("aur_session=") and "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/" in cookie
    assert "Secure" not in cookie and "Max-Age=" in cookie                       # plain http (a local panel) must still log in


def test_the_cookie_is_secure_over_https(browser):
    assert "Secure" in _set_cookie(browser.post("https://testserver/api/auth/login", json=ADMIN))


def test_behind_a_trusted_proxy_that_says_https_the_cookie_is_secure_but_a_visitor_cannot_claim_it(browser, monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "trusted_proxies", ["172.18.0.0/16"])
    proxy = TestClient(browser.app, client=("172.18.0.2", 5000))
    visitor = TestClient(browser.app, client=("203.0.113.9", 5000))
    forwarded = {"X-Forwarded-Proto": "https"}
    assert "Secure" in _set_cookie(proxy.post("/api/auth/login", json=ADMIN, headers=forwarded))
    assert "Secure" not in _set_cookie(proxy.post("/api/auth/login", json=ADMIN))                      # the proxy did not say https
    assert "Secure" not in _set_cookie(visitor.post("/api/auth/login", json=ADMIN, headers=forwarded))  # not our proxy: just a header


def test_a_cookie_session_reads_without_any_header(browser):
    _login(browser)
    me = browser.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["email"] == ADMIN["email"]
    assert browser.get("/api/jobs").status_code == 200


def test_no_cookie_and_no_header_is_still_a_401(browser):
    assert browser.get("/api/jobs").status_code == 401


def test_a_garbage_cookie_is_a_401_not_a_crash(browser):
    browser.cookies.set("aur_session", "not-a-jwt")
    assert browser.get("/api/jobs").status_code == 401


# ---- CSRF ---------------------------------------------------------------------------------------------------------

def test_changing_things_with_only_the_cookie_needs_the_csrf_header(browser):
    _login(browser)
    refused = browser.post("/api/queue/pause")
    assert refused.status_code == 403 and "CSRF" in refused.json()["detail"]
    assert browser.get("/api/queue").json()["paused"] is False                      # nothing happened
    assert browser.post("/api/queue/pause", headers=CSRF).status_code == 200
    assert browser.get("/api/queue").json()["paused"] is True


@pytest.mark.parametrize("method, path", [("put", "/api/settings/general"), ("delete", "/api/tokens/1"), ("post", "/api/jobs/batch"),
                                          ("put", "/api/uploads"), ("post", "/api/auth/2fa/setup")])
def test_every_kind_of_write_is_covered(browser, method, path):
    _login(browser)
    assert getattr(browser, method)(path).status_code == 403


def test_a_request_from_another_site_is_refused_even_with_the_header(browser):
    _login(browser)
    out = browser.post("/api/queue/pause", headers={**CSRF, "Origin": "https://evil.example"})
    assert out.status_code == 403 and "otro sitio" in out.json()["detail"]
    same = browser.post("/api/queue/pause", headers={**CSRF, "Origin": "http://testserver"})
    assert same.status_code == 200


def test_the_login_form_itself_works_without_the_header(browser):
    assert _login(browser).status_code == 200                                        # there is no session to protect yet


def test_scripts_with_a_bearer_token_are_not_asked_for_the_header(client, admin_headers):
    assert client.post("/api/queue/pause", headers=admin_headers).status_code == 200


def test_a_bearer_header_wins_over_a_cookie_and_needs_no_csrf(browser):
    token = _login(browser).json()["token"]
    other = browser.post("/api/queue/resume", headers={"Authorization": f"Bearer {token}"})
    assert other.status_code == 200


def test_api_tokens_are_unaffected(client, admin_headers):
    token = client.post("/api/tokens", headers=admin_headers, json={"name": "x"}).json()["token"]
    assert client.get("/api/jobs", headers={"Authorization": f"Bearer {token}"}).status_code == 200


# ---- ending and renewing the session ------------------------------------------------------------------------------

def test_logout_removes_the_cookie(browser):
    _login(browser)
    out = browser.post("/api/auth/logout", headers=CSRF)
    assert out.status_code == 204 and "Max-Age=0" in _set_cookie(out)
    assert browser.get("/api/auth/me").status_code == 401


def test_changing_the_password_replaces_the_cookie(browser):
    _login(browser)
    out = browser.post("/api/auth/password", headers=CSRF, json={"current_password": ADMIN["password"], "new_password": "another-long-password-2"})
    assert out.status_code == 200 and "aur_session=" in _set_cookie(out)
    assert browser.get("/api/auth/me").status_code == 200                           # this browser stays signed in
    old = browser.post("/api/auth/login", json=ADMIN)
    assert old.status_code == 401


def test_a_password_change_ends_the_old_cookie_of_another_browser(tmp_path, browser):
    token = _login(browser).json()["token"]
    browser.post("/api/auth/password", headers=CSRF, json={"current_password": ADMIN["password"], "new_password": "another-long-password-2"})
    stale = {"Cookie": f"aur_session={token}"}
    from fastapi.testclient import TestClient

    other = TestClient(browser.app)
    assert other.get("/api/auth/me", headers=stale).status_code == 401


# ---- security headers ---------------------------------------------------------------------------------------------

def test_every_answer_carries_the_security_headers(client):
    for path in ("/api/health", "/api/nothing-here", "/"):
        headers = client.get(path).headers
        assert "default-src 'self'" in headers["content-security-policy"] and "frame-ancestors 'none'" in headers["content-security-policy"]
        assert headers["x-content-type-options"] == "nosniff" and headers["x-frame-options"] == "DENY"
        assert headers["referrer-policy"] == "same-origin" and "camera=()" in headers["permissions-policy"]
        assert "strict-transport-security" not in headers                            # only over https


def test_hsts_is_added_over_https(client):
    assert "max-age=" in client.get("https://testserver/api/health").headers["strict-transport-security"]


def test_the_policy_allows_what_the_panel_needs_and_nothing_inline_for_scripts(client):
    policy = client.get("/api/health").headers["content-security-policy"]
    assert "script-src 'self';" in policy and "'unsafe-eval'" not in policy and "script-src 'self' 'unsafe-inline'" not in policy
    assert "img-src 'self' https: data:" in policy and "connect-src 'self'" in policy and "object-src 'none'" in policy


def test_the_policy_is_sent_once_not_duplicated(client):
    assert len(client.get("/api/health").headers.get_list("content-security-policy")) == 1


def test_cors_still_refuses_the_csrf_header_from_other_origins(client):
    out = client.options("/api/queue/pause", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST",
                                                     "Access-Control-Request-Headers": "x-aur-csrf"})
    assert out.status_code == 400 or "x-aur-csrf" not in out.headers.get("access-control-allow-headers", "").lower()
    assert "access-control-allow-origin" not in out.headers
