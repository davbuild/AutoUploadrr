from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import mount_frontend


def _client(tmp_path) -> TestClient:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>panel</html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("top secret", encoding="utf-8")

    app = FastAPI()

    @app.get("/api/ping")
    def ping() -> dict:
        return {"pong": True}

    mount_frontend(app, dist)
    return TestClient(app)


def test_client_routes_fall_back_to_index(tmp_path):
    c = _client(tmp_path)
    for path in ("/", "/jobs/2", "/settings"):
        r = c.get(path)
        assert r.status_code == 200 and "panel" in r.text, path


def test_assets_and_api_are_not_shadowed(tmp_path):
    c = _client(tmp_path)
    assert c.get("/assets/app.js").text == "console.log(1)"
    assert c.get("/api/ping").json() == {"pong": True}
    assert c.get("/api/nope").status_code == 404  # unknown API paths stay JSON 404s, not the panel


def test_no_path_traversal(tmp_path):
    c = _client(tmp_path)
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"):
        assert "top secret" not in c.get(path).text, path
