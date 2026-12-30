
import pytest

from app.uploader.models import MediaKind, MediaMetadata, Release
from app.uploader.trackers.unit3d import (
    Unit3dConfig,
    Unit3dTracker,
    name_rule_problems,
    payload_preview,
    release_group,
    spaced_name,
    tracker_name,
)


def _cfg(**rules) -> Unit3dConfig:
    return Unit3dConfig(name="EMU", base_url="https://emu.example", api_key="k", announce_url="https://emu.example/a/pk", **rules)


@pytest.mark.parametrize("name, group", [
    ("Movie.2020.1080p.WEB-DL.H.264-GRP", "GRP"),
    ("Movie.2020.1080p.BluRay.x264-D-Z0N3", "Z0N3"),
    ("Movie.2020.1080p.WEB-DL.H.264", ""),            # the tail after the last dash is a source, not a group
    ("Show.S01E01.720p.HDTV.x264-LOL", "LOL"),
    ("No dashes here", ""),
    ("Movie 2020 - Something Else", ""),
    ("Movie.2020-", ""),
    ("", ""),
])
def test_the_release_group_is_what_follows_the_last_dash_when_it_looks_like_one(name, group):
    assert release_group(name) == group


def test_banned_groups_are_compared_ignoring_case_and_spaces():
    cfg = _cfg(banned_groups=["  yify ", "RARBG", ""])
    assert name_rule_problems(cfg, "Movie.2020.1080p.WEB-DL.H.264-YIFY") == ["EMU no admite releases del grupo «YIFY»."]
    assert name_rule_problems(cfg, "Movie.2020.1080p.WEB-DL.H.264-rarbg")
    assert name_rule_problems(cfg, "Movie.2020.1080p.WEB-DL.H.264-GOOD") == []
    assert name_rule_problems(cfg, "Movie.2020.1080p.WEB-DL.H.264") == []


def test_a_banned_name_in_the_middle_is_not_a_group():
    assert name_rule_problems(_cfg(banned_groups=["WEB"]), "Movie.2020.1080p.WEB-DL.H.264-GRP") == []


def test_scene_names_list_what_is_wrong():
    cfg = _cfg(scene_names=True)
    assert name_rule_problems(cfg, "Movie.2020.1080p.WEB-DL.H.264-GRP") == []
    problem = name_rule_problems(cfg, "Película 2020 (1080p) WEB-DL-GRP")[0]
    assert "espacio" in problem and "«í»" in problem and "«(»" in problem and "«)»" in problem and "EMU" in problem
    assert name_rule_problems(_cfg(), "Película 2020 (1080p)") == []


def test_a_required_pattern():
    cfg = _cfg(name_pattern=r"^[A-Z][A-Za-z0-9.]*\.(19|20)\d\d\.")
    assert name_rule_problems(cfg, "Movie.2020.1080p-GRP") == []
    problem = name_rule_problems(cfg, "movie.2020.1080p-GRP")
    assert len(problem) == 1 and "no cumple el formato" in problem[0] and "EMU" in problem[0]


def test_every_rule_can_fire_at_once():
    cfg = _cfg(banned_groups=["BAD"], scene_names=True, name_pattern=r"^NOPE")
    assert len(name_rule_problems(cfg, "Mi película-BAD")) == 3


@pytest.mark.parametrize("pattern", ["(unclosed", "[a-", "*start", "x" * 201])
def test_an_invalid_pattern_cannot_be_stored(pattern):
    with pytest.raises(ValueError):
        _cfg(name_pattern=pattern)


def test_the_review_preview_reports_naming_problems_next_to_the_other_rules():
    release = Release(path="/media/x.mkv", name="Mi película-BAD", meta=MediaMetadata(kind=MediaKind.MOVIE, title="Mi película", year=2020, resolution="1080p", source="WEB-DL", tmdb_id=1))
    preview = payload_preview(_cfg(banned_groups=["BAD"], scene_names=True), release, False)
    assert any("grupo «BAD»" in p for p in preview["problems"]) and any("sin espacios" in p for p in preview["problems"])
    clean = Release(path="/media/x.mkv", name="Movie.2020.1080p.WEB-DL-GRP", meta=release.meta, screenshot_urls=["https://i/1.png"])
    assert not any("grupo" in p or "formato" in p for p in payload_preview(_cfg(banned_groups=["BAD"], scene_names=True), clean, False)["problems"])


# ---- through the API ------------------------------------------------------------------------------------------------

BODY = {"base_url": "https://emu.example", "api_key": "k", "announce_url": "https://emu.example/a/pk"}


def test_the_rules_are_saved_listed_and_kept_when_left_out(client, admin_headers):
    out = client.put("/api/settings/trackers/EMU", headers=admin_headers,
                     json={**BODY, "banned_groups": [" YIFY", "rarbg", "yify", ""], "name_pattern": r"^\w", "scene_names": True})
    assert out.status_code == 200
    detail = client.get("/api/settings/trackers/EMU", headers=admin_headers).json()
    assert detail["banned_groups"] == ["YIFY", "rarbg"] and detail["name_pattern"] == r"^\w" and detail["scene_names"] is True
    client.put("/api/settings/trackers/EMU", headers=admin_headers, json={**BODY, "min_screenshots": 3})
    again = client.get("/api/settings/trackers/EMU", headers=admin_headers).json()
    assert again["banned_groups"] == ["YIFY", "rarbg"] and again["scene_names"] is True              # leaving them out keeps them
    cleared = client.put("/api/settings/trackers/EMU", headers=admin_headers, json={**BODY, "banned_groups": [], "name_pattern": "", "scene_names": False})
    assert cleared.status_code == 200
    final = client.get("/api/settings/trackers/EMU", headers=admin_headers).json()
    assert (final["banned_groups"], final["name_pattern"], final["scene_names"]) == ([], "", False)


def test_a_bad_pattern_is_a_clear_422(client, admin_headers):
    out = client.put("/api/settings/trackers/EMU", headers=admin_headers, json={**BODY, "name_pattern": "(oops"})
    assert out.status_code == 422 and out.json()["detail"].startswith("El patrón del nombre no es una expresión regular válida")
    assert client.get("/api/settings/trackers/EMU", headers=admin_headers).status_code == 404       # nothing was saved


# ---- dots or spaces -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("dotted, spaced", [
    ("Paper.Birds.2010.1080p.WEB-DL.DDP2.0.H.264", "Paper Birds 2010 1080p WEB-DL DDP2.0 H.264"),
    ("Movie.2020.2160p.UHD.BluRay.REMUX.HDR.HEVC.TrueHD.Atmos.7.1-GRP", "Movie 2020 2160p UHD BluRay REMUX HDR HEVC TrueHD Atmos 7.1-GRP"),
    ("Show.S01E02.1080p.WEB-DL.DD+5.1.H.265-GRP", "Show S01E02 1080p WEB-DL DD+5.1 H.265-GRP"),
    ("Mr.Robot.2015.720p.HDTV.AAC.2.0.x264-GRP", "Mr Robot 2015 720p HDTV AAC 2.0 x264-GRP"),
    ("Movie.2.1080p.WEB-DL.H.264", "Movie 2 1080p WEB-DL H.264"),      # a number in the title is not a channel layout
    ("Already spaced 2020 1080p", "Already spaced 2020 1080p"),
])
def test_dots_between_words_become_spaces_but_the_ones_inside_a_value_stay(dotted, spaced):
    assert spaced_name(dotted) == spaced


def _paper_birds() -> Release:
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="Paper Birds", year=2010, resolution="1080p", source="WEB-DL", release_type="WEB-DL", tmdb_id=1)
    return Release(path="/media/x.mkv", name="Paper.Birds.2010.1080p.WEB-DL.DDP2.0.H.264", meta=meta, mediainfo_text="x", screenshot_urls=["https://i/1.png"])


def test_a_tracker_gets_the_name_in_its_own_style():
    release = _paper_birds()
    assert tracker_name(_cfg(), release.name) == release.name                                    # dots are the default
    assert tracker_name(_cfg(name_style="spaces"), release.name) == "Paper Birds 2010 1080p WEB-DL DDP2.0 H.264"
    sent = Unit3dTracker(_cfg(name_style="spaces"))._form(release, False)
    assert sent["name"] == "Paper Birds 2010 1080p WEB-DL DDP2.0 H.264"
    assert Unit3dTracker(_cfg())._form(release, False)["name"] == release.name
    shown = payload_preview(_cfg(name_style="spaces"), release, False)["fields"][0]
    assert shown["value"] == "Paper Birds 2010 1080p WEB-DL DDP2.0 H.264"


def test_the_rules_look_at_the_name_the_tracker_will_receive():
    release = _paper_birds()
    with_spaces = payload_preview(_cfg(name_style="spaces", scene_names=True), release, False)["problems"]
    assert any("sin espacios" in p for p in with_spaces)                       # spaces and scene names contradict each other: it is said
    assert not any("sin espacios" in p for p in payload_preview(_cfg(scene_names=True), release, False)["problems"])
    short = payload_preview(_cfg(name_style="spaces", max_name_length=42), release, False)["problems"]
    assert not any("admite nombres de hasta" in p for p in short)               # 42 characters with spaces, while the dotted one is 43


def test_the_name_style_is_saved_and_checked(client, admin_headers):
    assert client.put("/api/settings/trackers/EMU", headers=admin_headers, json={**BODY, "name_style": "spaces"}).status_code == 200
    assert client.get("/api/settings/trackers/EMU", headers=admin_headers).json()["name_style"] == "spaces"
    client.put("/api/settings/trackers/EMU", headers=admin_headers, json={**BODY, "min_screenshots": 2})
    assert client.get("/api/settings/trackers/EMU", headers=admin_headers).json()["name_style"] == "spaces"       # left out keeps it
    assert client.put("/api/settings/trackers/EMU", headers=admin_headers, json={**BODY, "name_style": "dots"}).status_code == 200
    assert client.get("/api/settings/trackers/EMU", headers=admin_headers).json()["name_style"] == "dots"
    assert client.put("/api/settings/trackers/EMU", headers=admin_headers, json={**BODY, "name_style": "camel"}).status_code == 422
