import json
import re
import tomllib
from pathlib import Path

import pytest

from app import version

ROOT = Path(__file__).resolve().parents[2]


def test_a_build_without_arguments_says_dev(monkeypatch):
    for name in ("AUR_VERSION", "AUR_COMMIT", "AUR_BUILT"):
        monkeypatch.delenv(name, raising=False)
    assert version.info() == {"version": "dev", "commit": "", "built": ""}


def test_the_image_build_arguments_reach_the_app(monkeypatch):
    monkeypatch.setenv("AUR_VERSION", "0.2.0")
    monkeypatch.setenv("AUR_COMMIT", "0123456789abcdef0123456789abcdef01234567")
    monkeypatch.setenv("AUR_BUILT", "2026-10-01T12:00:00Z")
    assert version.info() == {"version": "0.2.0", "commit": "0123456789ab", "built": "2026-10-01T12:00:00Z"}


def test_empty_arguments_count_as_missing(monkeypatch):
    monkeypatch.setenv("AUR_VERSION", "")
    assert version.info()["version"] == "dev"


def test_the_version_endpoint_needs_a_login_and_reports_the_build(client, admin_headers, monkeypatch):
    monkeypatch.setenv("AUR_VERSION", "0.2.0")
    monkeypatch.setenv("AUR_COMMIT", "abcdef1234567890")
    assert client.get("/api/version").status_code == 401
    out = client.get("/api/version", headers=admin_headers)
    assert out.status_code == 200 and out.json() == {"version": "0.2.0", "commit": "abcdef123456", "built": ""}
    token = client.post("/api/tokens", headers=admin_headers, json={"name": "x"}).json()["token"]
    assert client.get("/api/version", headers={"Authorization": f"Bearer {token}"}).status_code == 403


# ---- the release files agree with each other (skipped when only the backend folder is present, as in some containers) --------

needs_repo = pytest.mark.skipif(not (ROOT / "CHANGELOG.md").exists(), reason="the repository root is not available")


@needs_repo
def test_the_backend_and_frontend_versions_match_and_the_changelog_has_that_version():
    backend = tomllib.loads((ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    frontend = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))["version"]
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert backend == frontend
    assert re.search(rf"^## \[{re.escape(backend)}\]", changelog, re.M), f"CHANGELOG.md has no section for {backend}"


@needs_repo
def test_the_changelog_lists_versions_newest_first_with_unreleased_on_top():
    headings = re.findall(r"^## \[([^\]]+)\]", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
    assert headings[0] == "Sin publicar"
    numbers = [tuple(int(p) for p in h.split(".")) for h in headings[1:]]
    assert numbers == sorted(numbers, reverse=True)


@needs_repo
def test_the_dockerfile_declares_the_build_arguments():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    for arg in ("VERSION", "COMMIT", "BUILT"):
        assert f"ARG {arg}" in dockerfile
    assert "AUR_VERSION=$VERSION" in dockerfile
