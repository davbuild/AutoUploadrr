"""A new installation starts with the preset trackers, without any account data."""

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import init_db
from app.main import bootstrap_admin, create_app
from app.presetdata import PRESETS, load
from app.presets import preset_settings, preset_trackers
from app.settings_store import AppSettings, load_settings, save_settings
from app.uploader.models import AudioTrack, MediaKind, MediaMetadata
from app.uploader.nametemplate import render_name
from app.uploader.trackers.unit3d import Unit3dConfig

NAMES = [entry["name"] for entry in PRESETS["trackers"]]   # nothing here names a tracker: adding one needs no change


def _install(tmp_path, monkeypatch, *, before=None, prepare=None):
    for key, value in {"AUR_DATA_DIR": str(tmp_path), "AUR_SEED_DEFAULTS": "true", "AUR_BOOTSTRAP_ADMIN_EMAIL": "a@example.com",
                       "AUR_BOOTSTRAP_ADMIN_PASSWORD": "a-long-password-1"}.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    init_db(get_settings())
    if before is not None:
        save_settings(before)
    if prepare is not None:
        prepare()
    with TestClient(create_app(get_settings())):   # the real start-up
        return load_settings()


def test_a_new_installation_has_what_the_file_says_and_no_credentials(tmp_path, monkeypatch):
    saved = _install(tmp_path, monkeypatch)
    assert [t.name for t in saved.trackers] == NAMES and len(set(NAMES)) == len(NAMES)
    assert saved.default_trackers == [e["name"] for e in PRESETS["trackers"] if e.get("default", False)]
    assert all(t.api_key == t.announce_url == t.username == "" for t in saved.trackers)
    assert not any(t.personal_release for t in saved.trackers)   # each person says that of their own uploads
    general = PRESETS["general"]
    assert [(h.kind, h.api_key) for h in saved.image_hosts] == [(kind, "") for kind in general["image_hosts"]]
    assert (saved.screenshot_width, saved.add_trailer) == (general["screenshot_width"], general["add_trailer"])
    assert saved.name_template and saved.global_sig == PRESETS["signature"]


@pytest.mark.parametrize("tracker", preset_trackers(), ids=NAMES)
def test_the_templates_of_every_tracker_write_a_complete_name(tracker):
    meta = MediaMetadata(kind=MediaKind.MOVIE, title="Film", year=2020, resolution="1080p",
                         audio_tracks=[AudioTrack(language="es", codec="DD+", channels="5.1"), AudioTrack(language="es-419", codec="DD+", channels="5.1")])
    for template in (tracker.name_template, tracker.name_template_disc):
        if template:
            name = render_name(template, meta, tracker.language_codes)
            assert name.startswith("Film") and "{" not in name


def test_no_shipped_tracker_is_ticked_by_default():
    assert preset_settings().default_trackers == []


def test_a_new_tracker_needs_only_a_name_and_an_address(monkeypatch):
    monkeypatch.setitem(PRESETS, "trackers", [{"name": "XYZ", "base_url": "https://tracker.example"}])
    [added] = preset_trackers()
    assert added.signature == PRESETS["signature"] and added.type_ids == PRESETS["unit3d"]["type_ids"]


def test_a_misspelt_setting_is_reported(monkeypatch):
    monkeypatch.setitem(PRESETS, "trackers", [{"name": "XYZ", "base_url": "https://tracker.example", "nmae_template": "x"}])
    with pytest.raises(ValueError, match="nmae_template"):
        preset_trackers()


def test_an_installation_that_has_a_user_but_saved_nothing_gets_them_too(tmp_path, monkeypatch):
    def add_user():
        bootstrap_admin(get_settings())
    assert [t.name for t in _install(tmp_path, monkeypatch, prepare=add_user).trackers] == NAMES


def test_saved_settings_are_never_replaced(tmp_path, monkeypatch):
    assert _install(tmp_path, monkeypatch, before=AppSettings()).trackers == []


def test_every_key_of_the_shared_sections_is_a_real_setting():
    assert set(PRESETS["general"]) - {"name_templates_from"} <= set(AppSettings.model_fields)
    assert set(PRESETS["tracker_shared"]) | set(PRESETS["unit3d"]) <= set(Unit3dConfig.model_fields)


def test_a_folder_is_all_it_takes(tmp_path):
    (tmp_path / "general.toml").write_text('signature = "s"', encoding="utf-8")
    for folder, text in {"b": 'name = "B"\norder = 1', "a": 'name = "A"'}.items():
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "presets.toml").write_text(text, encoding="utf-8")
    assert [t["name"] for t in load(tmp_path)["trackers"]] == ["B", "A"]
    (tmp_path / "c").mkdir()
    with pytest.raises(ValueError, match="preset/c"):
        load(tmp_path)
