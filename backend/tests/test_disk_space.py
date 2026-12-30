import shutil
from collections import namedtuple

from app.diskspace import GIB, disk_usage, low_space_message

Usage = namedtuple("Usage", "total used free")


def _free(monkeypatch, gb: float):
    monkeypatch.setattr("app.diskspace.shutil.disk_usage", lambda path: Usage(100 * GIB, 0, int(gb * GIB)))


def test_the_guard_is_off_by_default(monkeypatch, tmp_path):
    _free(monkeypatch, 0)
    assert low_space_message(tmp_path, 0) is None


def test_enough_space_lets_it_start(monkeypatch, tmp_path):
    _free(monkeypatch, 50)
    assert low_space_message(tmp_path, 10) is None
    assert low_space_message(tmp_path, 50) is None          # exactly the minimum is still enough


def test_too_little_space_says_how_much_is_left_and_what_to_do(monkeypatch, tmp_path):
    _free(monkeypatch, 3.5)
    message = low_space_message(tmp_path, 10)
    assert "3.5 GB" in message and "10 GB" in message and "Reintentar" in message


def test_a_disk_that_cannot_be_read_never_blocks(monkeypatch, tmp_path):
    def boom(path):
        raise OSError("no such device")
    monkeypatch.setattr("app.diskspace.shutil.disk_usage", boom)
    assert low_space_message(tmp_path, 10) is None


def test_a_folder_that_does_not_exist_yet_uses_its_closest_parent(tmp_path):
    usage = disk_usage(tmp_path / "downloads" / "job-1")
    # same disk: compare the size, not the free space, which other tests running at the same time change between two readings
    assert usage.total == shutil.disk_usage(tmp_path).total


# ---- settings, dashboard and the upload itself ------------------------------------------------------------

def test_the_minimum_is_a_setting(client, admin_headers):
    assert client.get("/api/settings", headers=admin_headers).json()["min_free_gb"] == 0
    saved = client.put("/api/settings/general", headers=admin_headers, json={"min_free_gb": 12.5}).json()
    assert saved["min_free_gb"] == 12.5
    other = client.put("/api/settings/general", headers=admin_headers, json={"screenshots": 3}).json()
    assert other["min_free_gb"] == 12.5                                # leaving it out keeps it
    assert client.put("/api/settings/general", headers=admin_headers, json={"min_free_gb": -1}).status_code == 422
    assert client.put("/api/settings/general", headers=admin_headers, json={"min_free_gb": "lots"}).status_code == 422


def test_the_dashboard_reports_the_minimum(client, admin_headers, monkeypatch):
    _free(monkeypatch, 20)
    client.put("/api/settings/general", headers=admin_headers, json={"min_free_gb": 5})
    disk = client.get("/api/stats", headers=admin_headers).json()["disk"]
    assert disk == {"free": 20 * GIB, "total": 100 * GIB, "min_free": 5 * GIB}
