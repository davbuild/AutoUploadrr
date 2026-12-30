"""What a new installation starts with, as written in the preset folder."""

from __future__ import annotations

from app.db import session_scope
from app.orm import KV
from app.presetdata import PRESETS, RECOMMENDED_NAMES
from app.settings_store import KEY, AppSettings, save_settings
from app.uploader.imagehost import ImageHostConfig
from app.uploader.trackers.unit3d import Unit3dConfig

_SIGNATURES = ("signature", "anon_signature", "pr_signature", "anon_pr_signature")


def preset_trackers() -> list[Unit3dConfig]:
    trackers = []
    for entry in PRESETS["trackers"]:
        data = {**dict.fromkeys(_SIGNATURES, PRESETS["signature"]), **PRESETS["tracker_shared"], **entry,
                "api_key": "", "announce_url": ""}
        data.pop("default", None)
        data.pop("order", None)
        if unknown := sorted(set(data) - set(Unit3dConfig.model_fields)):   # pydantic would drop a typo in silence
            raise ValueError(f"preset folder, tracker {data.get('name')!r}: unknown setting {', '.join(unknown)}")
        trackers.append(Unit3dConfig.model_validate(data))
    return trackers


def preset_settings() -> AppSettings:
    general = dict(PRESETS["general"])
    if general.pop("name_templates_from", ""):
        general.update(RECOMMENDED_NAMES)
    if general.get("use_global_sigs"):
        general.update(dict.fromkeys(("global_sig", "global_anon_sig", "global_pr_sig", "global_anon_pr_sig"), PRESETS["signature"]))
    general["image_hosts"] = [ImageHostConfig(kind=kind) for kind in general.get("image_hosts", [])]
    trackers = preset_trackers()
    return AppSettings.model_validate({**general, "trackers": trackers, "default_trackers": [entry["name"] for entry in PRESETS["trackers"] if entry.get("default", False)]})


def seed_defaults() -> bool:
    """Save them only while no settings have ever been saved: saved settings are never touched."""
    with session_scope() as db:
        if db.get(KV, KEY) is not None:
            return False
    save_settings(preset_settings())
    return True
