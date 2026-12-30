"""Import an Uploadrr / Upload-Assistant ``config.py`` without executing it.

The file is a single ``config = {...}`` literal, so ``ast.literal_eval`` reads it safely.
Only UNIT3D-style entries (announce URL + API key, both filled in) are converted; anything
still holding a placeholder is skipped and reported.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from app.uploader.imagehost import IMAGE_HOST_KINDS, ImageHostConfig
from app.uploader.qbit import QbitConfig
from app.uploader.trackers.unit3d import Unit3dConfig

_PLACEHOLDERS = ("YOUR_PASSKEY", "API_KEY", "<YOUR_PASSKEY>", "PASSWORD", "USERNAME")


@dataclass
class ImportedConfig:
    trackers: list[Unit3dConfig] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)  # tracker -> reason
    tmdb_api_key: str | None = None
    image_hosts: list[ImageHostConfig] = field(default_factory=list)
    qbit: QbitConfig | None = None
    default_trackers: list[str] = field(default_factory=list)
    globals: dict[str, object] = field(default_factory=dict)  # AppSettings fields the config set
    ignored: list[str] = field(default_factory=list)  # options this app has no use for


# Options of Upload Assistant / Uploadrr that only make sense there; reported, never applied.
_UNSUPPORTED_DEFAULT = ("add_logo", "imdb_api", "tvmaze_api", "inline_imgs", "sfx_on_prompt")
_UNSUPPORTED_AUTO = ("delay", "description_folder")


def _number(value: object, low: float, high: float, cast=int):
    """Config values are often strings ("600"); accept those, clamp, and drop anything unusable."""
    try:
        return min(max(cast(float(str(value).strip())), low), high)
    except (TypeError, ValueError):
        return None


def _flag(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    return True if text in {"true", "1", "yes"} else False if text in {"false", "0", "no"} else None


def _import_globals(data: dict, out: ImportedConfig) -> None:
    default, auto = data.get("DEFAULT", {}), data.get("AUTO", {})
    picks: dict[str, object] = {
        "screenshots": _number(default.get("screens"), 0, 12) if "screens" in default else None,
        "screenshot_width": _number(default.get("img_size"), 100, 1200) if "img_size" in default else None,
        "add_trailer": _flag(default["add_trailer"]) if "add_trailer" in default else None,
        "screenshot_optimize": _flag(default["optimize_images"]) if "optimize_images" in default else None,
        "use_global_sigs": _flag(default["use_global_sigs"]) if "use_global_sigs" in default else None,
        "dupe_similarity": _number(auto.get("dupe_similarity"), 50, 100) if "dupe_similarity" in auto else None,
        "size_tolerance": _number(auto.get("size_tolerance"), 0, 50, float) if "size_tolerance" in auto else None,
    }
    for source, target in (("global_sig", "global_sig"), ("global_anon_sig", "global_anon_sig"),
                           ("global_pr_sig", "global_pr_sig"), ("global_anon_pr_sig", "global_anon_pr_sig")):
        if isinstance(default.get(source), str):
            picks[target] = default[source]
    out.globals = {k: v for k, v in picks.items() if v is not None}

    out.ignored += [f"DEFAULT.{k}" for k in _UNSUPPORTED_DEFAULT if k in default]
    out.ignored += [f"AUTO.{k}" for k in _UNSUPPORTED_AUTO if k in auto]
    clients = data.get("TORRENT_CLIENTS", {})
    out.ignored += [f"TORRENT_CLIENTS.{k}" for k, v in clients.items()
                    if isinstance(v, dict) and v.get("torrent_client") not in (None, "qbit")]


# Uploadrr's sample values are SHOUTY_SNAKE names such as IMGBB_API or PTPIMG_API_KEY.
_SAMPLE_NAME = re.compile(r"^<?[A-Z][A-Z0-9_]*_(API|KEY|PASS|PASSKEY|USER|ID)(_KEY)?>?$")


def _is_placeholder(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return True
    return any(p in value for p in _PLACEHOLDERS) or bool(_SAMPLE_NAME.match(value))


def parse_config_text(text: str) -> dict:
    _, _, literal = text.partition("config =")
    if not literal:
        raise ValueError("no se encontró ninguna asignación «config = {...}»")
    try:
        data = ast.literal_eval(literal.strip())
    except (ValueError, SyntaxError) as exc:
        raise ValueError(f"el config no es un literal de Python sencillo: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("el config no es un diccionario")
    return data


# Uploadrr's img_host_N names -> our host kinds ("pixhos" is how its config spells pixhost).
_HOST_ALIASES = {"imgbb": "imgbb", "pixhos": "pixhost", "pixhost": "pixhost", "ptscreens": "ptscreens",
                 "lensdump": "lensdump", "oeimg": "oeimg", "ptpimg": "ptpimg", "imgbox": "imgbox"}


def _import_image_hosts(default: dict, out: ImportedConfig) -> None:
    """Keep the configured order (img_host_1, img_host_2...) and only hosts we can really use."""
    ordered = sorted(
        (k for k in default if re.fullmatch(r"img_host_\d+", k)), key=lambda k: int(k.rsplit("_", 1)[1])
    )
    for key in ordered:
        name = str(default[key]).lower()
        kind = _HOST_ALIASES.get(name)
        if kind is None:
            out.skipped[f"image host {name}"] = "not supported"
            continue
        if any(h.kind == kind for h in out.image_hosts):
            continue
        api_key = default.get(f"{kind}_api", "")
        if IMAGE_HOST_KINDS[kind] and _is_placeholder(api_key):
            out.skipped[f"image host {name}"] = "no real API key"
            continue
        out.image_hosts.append(ImageHostConfig(kind=kind, api_key=api_key if IMAGE_HOST_KINDS[kind] else ""))


def import_config(data: dict) -> ImportedConfig:
    out = ImportedConfig()
    default = data.get("DEFAULT", {})
    if not _is_placeholder(default.get("tmdb_api")):
        out.tmdb_api_key = default["tmdb_api"]
    _import_image_hosts(default, out)
    _import_globals(data, out)

    qbit = data.get("qbit") or data.get("TORRENT_CLIENTS", {}).get("qbit") or {}
    if qbit.get("qbit_url") and not _is_placeholder(qbit.get("qbit_pass")):
        parts = urlsplit(qbit["qbit_url"])
        layout = qbit.get("content_layout")
        verify = _flag(qbit["VERIFY_WEBUI_CERTIFICATE"]) if "VERIFY_WEBUI_CERTIFICATE" in qbit else None
        out.qbit = QbitConfig(
            host=f"{parts.scheme}://{parts.hostname}",
            port=int(qbit.get("qbit_port") or parts.port or 8080),
            username=qbit.get("qbit_user", ""),
            password=qbit["qbit_pass"],
            content_layout=layout if layout in ("Original", "Subfolder", "NoSubfolder") else None,
            verify_certificate=True if verify is None else verify,
        )
        if qbit.get("torrent_storage_dir"):
            # a path from the machine that ran Uploadrr; almost never valid inside this container
            out.ignored.append("qbit.torrent_storage_dir (set it in Settings with a path this app can write)")

    trackers = data.get("TRACKERS", {})
    default_names = trackers.get("default_trackers", "")
    out.default_trackers = [t.strip() for t in str(default_names).split(",") if t.strip()]

    for name, entry in trackers.items():
        if not isinstance(entry, dict):
            continue
        announce, api_key = entry.get("announce_url"), entry.get("api_key")
        if not entry:
            out.skipped[name] = "empty entry"
        elif api_key is None or announce is None:
            out.skipped[name] = "not an API tracker (no announce_url/api_key)"
        elif _is_placeholder(announce) or _is_placeholder(api_key):
            out.skipped[name] = "still has placeholder credentials"
        else:
            parts = urlsplit(announce)
            out.trackers.append(
                Unit3dConfig(
                    name=name,
                    base_url=f"{parts.scheme}://{parts.netloc}",
                    api_key=api_key,
                    announce_url=announce,
                    signature=entry.get("signature", ""),
                    anon_signature=entry.get("anon_signature", ""),
                    pr_signature=entry.get("pr_signature", ""),
                    anon_pr_signature=entry.get("anon_pr_signature", ""),
                    anon=_flag(entry.get("anon", False)) or False,
                )
            )
    return out
