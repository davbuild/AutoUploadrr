import shutil
import subprocess

import pytest

from app.uploader.config_import import ImportedConfig, _import_globals
from app.uploader.screenshots import take_screenshots

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


def _video(path):
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc2=duration=6:size=640x360:rate=10", "-pix_fmt", "yuv420p", str(path)],
                   check=True, capture_output=True)
    return path


def _pixels(png) -> str:
    """MD5 of the decoded pixels, so two files with different compression but the same picture compare equal."""
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(png), "-f", "md5", "-"], capture_output=True, text=True, check=True)
    return out.stdout.strip()


@needs_ffmpeg
def test_optimized_screenshots_are_smaller_with_identical_pixels(tmp_path):
    video = _video(tmp_path / "a.mkv")
    plain = take_screenshots(video, tmp_path / "plain", times=[2.0, 4.0])
    small = take_screenshots(video, tmp_path / "small", times=[2.0, 4.0], optimize=True)
    for before, after in zip(plain, small, strict=True):
        assert after.stat().st_size < before.stat().st_size
        assert _pixels(after) == _pixels(before)


@needs_ffmpeg
def test_optimizing_is_off_unless_asked_for_in_the_function(tmp_path):
    video = _video(tmp_path / "a.mkv")
    default = take_screenshots(video, tmp_path / "d", times=[3.0])[0]
    explicit = take_screenshots(video, tmp_path / "e", times=[3.0], optimize=False)[0]
    assert default.read_bytes() == explicit.read_bytes()


def test_the_setting_defaults_on_and_can_be_switched_off(client, admin_headers):
    assert client.get("/api/settings", headers=admin_headers).json()["screenshot_optimize"] is True
    assert client.put("/api/settings/general", headers=admin_headers, json={"screenshot_optimize": False}).json()["screenshot_optimize"] is False
    assert client.put("/api/settings/general", headers=admin_headers, json={"screenshots": 5}).json()["screenshot_optimize"] is False


@pytest.mark.parametrize("value, expected", [(True, True), ("true", True), ("False", False), ("no", False)])
def test_optimize_images_in_an_uploadrr_config_is_now_imported(value, expected):
    out = ImportedConfig()
    _import_globals({"DEFAULT": {"optimize_images": value}}, out)
    assert out.globals["screenshot_optimize"] is expected
    assert "DEFAULT.optimize_images" not in out.ignored


def test_an_unreadable_optimize_images_value_is_skipped():
    out = ImportedConfig()
    _import_globals({"DEFAULT": {"optimize_images": "maybe"}}, out)
    assert "screenshot_optimize" not in out.globals
