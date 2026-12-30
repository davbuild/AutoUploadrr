"""The contents of the preset folder: every tracker id and preset. It imports nothing of the application, so any module can read it."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

FOLDER = Path(__file__).with_name("preset")


def _read(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def load(folder: Path = FOLDER) -> dict[str, Any]:
    """general.toml, plus "trackers": one entry per subfolder, by its `order` and then its name."""
    trackers = []
    for sub in sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))):
        if not (sub / "presets.toml").is_file():
            raise ValueError(f"preset/{sub.name} has no presets.toml")
        trackers.append(_read(sub / "presets.toml"))
    trackers.sort(key=lambda t: (t.get("order", 1000), t["name"]))
    if len({t["name"] for t in trackers}) != len(trackers):
        raise ValueError("two presets have the same tracker name")
    return {**_read(folder / "general.toml"), "trackers": trackers}


PRESETS = load()


def _tracker(name: str) -> dict[str, Any]:
    return next((t for t in PRESETS["trackers"] if t["name"] == name), {})


_SOURCE = _tracker(PRESETS["general"].get("name_templates_from", ""))
RECOMMENDED_NAMES: dict[str, str] = {key: _SOURCE.get(key, "") for key in ("name_template", "name_template_disc", "name_template_game")}
NOBS_GAME_IDS: dict[str, dict] = {key: _tracker("NOBS").get(key, {}) for key in ("game_category_ids", "game_type_ids", "game_groups")}
