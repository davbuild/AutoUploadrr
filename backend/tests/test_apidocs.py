from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import mount_frontend


def test_the_default_public_documentation_is_off(client):
    for path in ("/docs", "/redoc", "/openapi.json"):                                       # with the panel built these paths give the app, not a schema
        out = client.get(path)
        assert "swagger" not in out.text.lower() and '"openapi"' not in out.text, path


def test_the_page_needs_a_login_and_sends_visitors_to_the_panel(client, admin_headers):
    out = client.get("/api/docs", follow_redirects=False)
    assert out.status_code == 303 and out.headers["location"] == "/"
    page = client.get("/api/docs", headers=admin_headers)
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html") and page.headers["cache-control"] == "no-store"


def test_an_api_token_is_not_a_login_for_the_page(client, admin_headers):
    token = client.post("/api/tokens", headers=admin_headers, json={"name": "x"}).json()["token"]
    assert client.get("/api/docs", headers={"Authorization": f"Bearer {token}"}, follow_redirects=False).status_code == 303
    assert client.get("/api/openapi.json", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_the_page_loads_only_the_panels_own_files_and_has_no_inline_script(client, admin_headers):
    html = client.get("/api/docs", headers=admin_headers).text
    assert "/docs-assets/swagger-ui-bundle.js" in html and "/docs-assets/swagger-ui.css" in html and "/api/docs/init.js" in html
    assert "http://" not in html and "https://" not in html                                  # no CDN: the security policy would block it
    import re
    assert all(m.group(1).strip() == "" for m in re.finditer(r"<script[^>]*>(.*?)</script>", html, re.S))      # every script is a file
    policy = client.get("/api/docs", headers=admin_headers).headers["content-security-policy"]
    assert "script-src 'self'" in policy and "unsafe-inline" not in policy.split("script-src")[1].split(";")[0]


def test_the_start_up_script_points_at_the_schema_and_adds_the_csrf_header(client):
    out = client.get("/api/docs/init.js")
    assert out.status_code == 200 and "javascript" in out.headers["content-type"]
    assert '"/api/openapi.json"' in out.text and "X-AUR-CSRF" in out.text and "SwaggerUIBundle" in out.text


def test_the_schema_needs_a_login(client, admin_headers):
    assert client.get("/api/openapi.json").status_code == 401
    out = client.get("/api/openapi.json", headers=admin_headers)
    assert out.status_code == 200 and out.headers["content-type"].startswith("application/json")


def test_the_schema_describes_the_api_and_how_to_sign_in(client, admin_headers, monkeypatch):
    monkeypatch.setenv("AUR_VERSION", "1.2.3")
    app = client.app
    app.openapi_schema = None                                                               # built again with this version
    schema = client.get("/api/openapi.json", headers=admin_headers).json()
    assert schema["info"]["title"] == "AutoUploadrr API" and schema["info"]["version"] == "1.2.3"
    assert "X-AUR-CSRF" in schema["info"]["description"] and "aur_" in schema["info"]["description"]
    assert {"/api/jobs", "/api/jobs/{job_id}/approve", "/api/tmdb/search", "/api/arr/job/{job_id}", "/api/metrics"} <= set(schema["paths"])
    assert not any(p.startswith("/api/docs") or p == "/api/openapi.json" for p in schema["paths"])      # the documentation does not document itself
    assert set(schema["components"]["securitySchemes"]) == {"bearer", "session"} and schema["security"] == [{"session": []}, {"bearer": []}]
    described = {t["name"] for t in schema["tags"] if t.get("description")}
    used = {tag for item in schema["paths"].values() for op in item.values() for tag in op.get("tags", [])}
    assert used <= described, used - described                                              # every group of routes has a description
    app.openapi_schema = None


def test_an_unversioned_build_still_gives_a_valid_version(client, admin_headers, monkeypatch):
    monkeypatch.delenv("AUR_VERSION", raising=False)
    client.app.openapi_schema = None
    assert client.get("/api/openapi.json", headers=admin_headers).json()["info"]["version"] == "0.0.0-dev"
    client.app.openapi_schema = None


def test_the_swagger_files_are_served_from_the_panels_dist_folder(tmp_path):
    dist = tmp_path / "dist"
    (dist / "docs-assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html></html>")
    (dist / "docs-assets" / "swagger-ui-bundle.js").write_text("window.SwaggerUIBundle = function () {};")
    (dist / "docs-assets" / "swagger-ui.css").write_text(".swagger-ui {}")
    bare = FastAPI()
    mount_frontend(bare, dist)
    page = TestClient(bare)
    js = page.get("/docs-assets/swagger-ui-bundle.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    assert page.get("/docs-assets/swagger-ui.css").headers["content-type"].startswith("text/css")
