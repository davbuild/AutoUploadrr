from pathlib import Path

import pytest

from app.uploader.models import MediaKind, MediaMetadata, Release
from app.uploader.naming import is_standard_definition
from app.uploader.trackers.unit3d import Unit3dConfig, Unit3dTracker, payload_preview


@pytest.mark.parametrize(
    "resolution, expected",
    [("480p", True), ("480i", True), ("576p", True), ("576i", True), ("360p", True), ("240p", True),
     ("720p", False), ("1080p", False), ("1080i", False), ("2160p", False), ("4320p", False),
     (" 576P ", True), ("", False), (None, False), ("SD", False), ("p480", False), ("12345p", False)],
)
def test_which_resolutions_count_as_standard_definition(resolution, expected):
    assert is_standard_definition(resolution) is expected


def _cfg():
    return Unit3dConfig(name="T", base_url="https://t.example", api_key="k", announce_url="https://t.example/a/p")


def _release(resolution):
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="M", tmdb_id=1, resolution=resolution, source="WEB-DL")
    return Release(path=Path("/x"), meta=meta, name="M")


@pytest.mark.parametrize("resolution, sd", [("480p", "1"), ("576p", "1"), ("720p", "0"), ("1080p", "0"), ("2160p", "0")])
def test_the_upload_form_flags_sd_releases(resolution, sd):
    assert Unit3dTracker(_cfg())._form(_release(resolution), False)["sd"] == sd


def test_the_review_shows_what_will_be_sent():
    rows = {f["label"]: f for f in payload_preview(_cfg(), _release("480p"), False)["fields"]}
    assert rows["Definición estándar"] == {"label": "Definición estándar", "value": "sí", "sent": "sd = 1"}
    hd = {f["label"]: f for f in payload_preview(_cfg(), _release("1080p"), False)["fields"]}
    assert hd["Definición estándar"]["value"] == "no" and hd["Definición estándar"]["sent"] == "sd = 0"


def test_the_upload_form_sends_the_staff_flags_switched_off():
    form = Unit3dTracker(_cfg())._form(_release("1080p"), False)
    for flag in ("featured", "free", "doubleup", "refundable", "sticky"):
        assert form[flag] == "0"


def test_a_tracker_can_turn_its_staff_flags_on():
    cfg = _cfg().model_copy(update={"staff_flags": ["free", "sticky"]})
    form = Unit3dTracker(cfg)._form(_release("1080p"), False)
    assert (form["free"], form["sticky"], form["featured"], form["internal"]) == ("1", "1", "0", "0")
