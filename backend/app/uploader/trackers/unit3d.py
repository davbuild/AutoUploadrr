from __future__ import annotations

import asyncio
import re
import time
from difflib import SequenceMatcher
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field, field_validator, model_validator

from app.presetdata import PRESETS
from app.uploader.description import final_description
from app.uploader.games import GAME_GROUPS, group_of
from app.uploader.mediainfo import content_size
from app.uploader.models import MediaKind, Release, TrackerResult
from app.uploader.nametemplate import (
    NAME_PLACEHOLDERS,
    audio_without_language,
    render_name,
    template_for,
    unknown_name_placeholders,
)
from app.uploader.naming import describe_scope, is_standard_definition
from app.uploader.retry import TRANSIENT_STATUS, TrackerUnavailable
from app.uploader.trackers.base import Tracker

STOCK_CATEGORY_IDS: dict[str, int] = PRESETS["unit3d"]["category_ids"]
STOCK_TYPE_IDS: dict[str, int] = PRESETS["unit3d"]["type_ids"]
STOCK_RESOLUTION_IDS: dict[str, int] = PRESETS["unit3d"]["resolution_ids"]
LEGACY_TYPE_IDS = {"BluRay": 2, "Encode": 3, "WEB-DL": 4, "WEBRip": 5, "HDTV": 6}


class Unit3dConfig(BaseModel):
    """Per-tracker settings. The numeric ids differ between UNIT3D sites; fill them per site."""

    name: str
    base_url: str  # e.g. https://tracker.example
    api_key: str
    announce_url: str  # with the user's passkey
    source_tag: str | None = None
    signature: str = ""
    anon_signature: str = ""
    pr_signature: str = ""  # used instead of `signature` when the tracker is set to personal releases
    anon_pr_signature: str = ""
    anon: bool = False  # upload anonymously to this tracker even if the job did not ask for it
    personal_release: bool = False
    staff_flags: list[Literal["internal", "featured", "free", "doubleup", "refundable", "sticky"]] = []  # staff-only flags sent as 1; the rest go as 0
    username: str = ""  # the account on the tracker: lets the panel list what it has uploaded, also by hand
    # Tracker rules. Anything that breaks one is reported in the review step, before uploading.
    min_screenshots: int = 0  # some trackers reject uploads with fewer linked screenshots
    require_imdb: bool = False  # the release must carry an IMDb id
    min_description_chars: int = 0  # shortest accepted description (0 = no rule)
    max_name_length: int = 0  # longest accepted release name (0 = no rule)
    banned_groups: list[str] = []  # release groups the tracker does not accept (compared ignoring case)
    name_pattern: str = ""  # a regular expression the release name must match (empty = no rule)
    scene_names: bool = False  # the name may only use letters, digits, dots, dashes and underscores (no spaces or accents)
    name_style: Literal["dots", "spaces"] = "dots"  # how the release name is sent: Paper.Birds.2010.1080p... or Paper Birds 2010 1080p...
    description_template: str = Field(default="", max_length=10_000)  # layout of the generated description; empty = the global one
    # Names written from a template (see nametemplate.NAME_PLACEHOLDERS). A release type with a template gets its name from it, ignoring
    # name_style and scene_names; one without keeps the plain name.
    name_template: str = Field(default="", max_length=400)         # Encode, WEB-DL, WEBRip, HDTV
    name_template_disc: str = Field(default="", max_length=400)    # Full Disc, Remux
    name_template_game: str = Field(default="", max_length=400)
    use_general_name: bool = True   # an empty template takes the general one (Settings > General); off = the plain name
    language_codes: dict[str, str] = {}   # MediaInfo language -> three letters, for the ones this tracker writes differently ("es-419": "LAT")
    screenshot_width: int = Field(default=0, ge=0, le=1200)   # [img=N] of the screenshots in the description; 0 = the global width
    screenshot_links: bool = True   # each screenshot is a link to the full image; off = just the image
    require_direct_images: bool = False   # warn about screenshot links that are an image viewer's page instead of the image file
    forbidden_file_chars: bool = False   # warn when a file or folder of the torrent has a character Windows and the tracker refuse
    # Duplicate check: names at least this similar (0-100) count as the same release, and so does
    # a same-TMDb release whose size is within size_tolerance percent. Filled from the global settings.
    dupe_similarity: int = 100
    size_tolerance: float = 0
    # UNIT3D stock ids (the preset folder); a site that renumbers them overrides these per tracker.
    category_ids: dict[str, int] = dict(STOCK_CATEGORY_IDS)
    # Games. Category: by group ("arcade", "consolas", "pc"), with "game" as the one used when the group has no id.
    # Type: by platform key ("PS4", "SNES"...), with "Game" as the fallback. Empty = this tracker has no game ids yet.
    game_category_ids: dict[str, int] = {}
    game_type_ids: dict[str, int] = {}
    games: bool | None = None   # takes games; None = decided by whether it has game ids
    game_groups: dict[str, str] = {}   # platform key -> group, for the ones this tracker files differently from the usual
    type_ids: dict[str, int] = dict(STOCK_TYPE_IDS)
    resolution_ids: dict[str, int] = dict(STOCK_RESOLUTION_IDS)

    def accepts_games(self) -> bool:
        return bool(self.game_category_ids) if self.games is None else self.games

    @field_validator("game_groups")
    @classmethod
    def _valid_groups(cls, value: dict[str, str]) -> dict[str, str]:
        bad = sorted(g for g in value.values() if g not in GAME_GROUPS)
        if bad:
            raise ValueError(f"grupo de juegos desconocido: {bad[0]} (usa {', '.join(GAME_GROUPS)})")
        return value

    @field_validator("name_template", "name_template_disc", "name_template_game")
    @classmethod
    def _valid_name_template(cls, value: str) -> str:
        unknown = unknown_name_placeholders(value)
        if unknown:
            raise ValueError(f"la plantilla del nombre usa {{{unknown[0]}}}, que no existe (usa {', '.join('{' + n + '}' for n in NAME_PLACEHOLDERS)})")
        return value

    @field_validator("name_pattern")
    @classmethod
    def _valid_pattern(cls, value: str) -> str:
        if len(value) > 200:
            raise ValueError("el patrón del nombre es demasiado largo (máximo 200 caracteres)")
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError(f"el patrón del nombre no es una expresión regular válida ({exc})") from exc
        return value

    @model_validator(mode="after")
    def _upgrade_old_default_types(self) -> Unit3dConfig:
        # Before Encode / Remux / Full Disc were told apart, the stock map had one "BluRay" entry (id 2). A tracker
        # still carrying exactly that map never customised it, so it moves to the current stock map.
        if self.type_ids == LEGACY_TYPE_IDS:
            self.type_ids = dict(STOCK_TYPE_IDS)
        return self


def resolve_ids(cfg: Unit3dConfig, meta) -> tuple[dict[str, int], list[tuple[str, str]]]:
    """Map category, type (source) and resolution to this tracker's ids.

    Returns (ids found, [(field, value) that have no id]); never raises, so the review step can
    show every problem at once instead of the upload failing on the first one.
    """
    ids: dict[str, int] = {}
    missing: list[tuple[str, str]] = []
    if meta.kind is MediaKind.GAME:                      # a game has no resolution; its ids come from the game tables
        group = group_of(cfg.game_groups, meta.platform_key)
        category = group if group in cfg.game_category_ids else "game"
        for field, table, key in (("category_id", cfg.game_category_ids, category), ("type_id", cfg.game_type_ids, type_key(cfg, meta))):
            if key in table:
                ids[field] = table[key]
            else:
                missing.append((field, key))
        return ids, missing
    for field, table, key in (
        ("category_id", cfg.category_ids, meta.kind.value),
        ("type_id", cfg.type_ids, type_key(cfg, meta)),
        ("resolution_id", cfg.resolution_ids, meta.resolution or ""),
    ):
        if key in table:
            ids[field] = table[key]
        else:
            missing.append((field, key))
    return ids, missing


def type_key(cfg: Unit3dConfig, meta) -> str:
    """The entry of the tracker's type table that applies: the release type when the tracker knows it, else the
    source (a map written before types were told apart still has "BluRay"), else the release type as the reason."""
    if meta.kind is MediaKind.GAME:
        return meta.platform_key if meta.platform_key in cfg.game_type_ids else "Game"
    for key in (meta.release_type, meta.source):
        if key and key in cfg.type_ids:
            return key
    return meta.release_type or meta.source or ""


_SCENE_BAD = re.compile(r"[^A-Za-z0-9._-]")
_DOWNLOAD_LINK = re.compile(r"/torrents?/download/")
MAX_TORRENT_BYTES = 20 * 1024 * 1024

# Dots that belong to a value and stay when the others become spaces: DDP2.0 / DD+5.1, a channel layout on its own (Atmos.7.1), H.264 / H.265.
_VALUE_DOTS = (
    re.compile(r"(?<=[A-Za-z+]\d)\.(?=\d(?!\w))"),
    re.compile(r"(?<!\w)\d\.(?=\d(?!\w))"),
    re.compile(r"(?<=\bH)\.(?=26[45]\b)"),
)
_KEPT = ""          # stands for a dot that stays while the others are replaced


def spaced_name(name: str) -> str:
    """`Paper.Birds.2010.1080p.WEB-DL.DDP2.0.H.264-GRP` -> `Paper Birds 2010 1080p WEB-DL DDP2.0 H.264-GRP`: the dots between words become
    spaces, the ones inside a value (2.0, 5.1, H.264) are kept."""
    for pattern in _VALUE_DOTS:
        name = pattern.sub(lambda m: m.group(0).replace(".", _KEPT), name)
    return name.replace(".", " ").replace(_KEPT, ".")


def uses_name_template(cfg: Unit3dConfig, meta=None) -> bool:
    """The tracker writes the name of this release (or, without one, of any release) from a template."""
    if meta is None:
        return bool(cfg.name_template or cfg.name_template_disc or cfg.name_template_game)
    return bool(template_for(meta, cfg.name_template, cfg.name_template_disc, cfg.name_template_game).strip())


def tracker_name(cfg: Unit3dConfig, name: str, release: Release | None = None) -> str:
    """The release name as this tracker gets it: written by hand for it in the review, else from its name template, else the plain name
    (with spaces instead of dots when the tracker wants that)."""
    if release is not None:
        if cfg.name in release.name_overrides:
            return release.name_overrides[cfg.name]
        template = template_for(release.meta, cfg.name_template, cfg.name_template_disc, cfg.name_template_game).strip()
        if template:
            return render_name(template, release.meta, cfg.language_codes) or name
    return spaced_name(name) if cfg.name_style == "spaces" else name


def release_group(name: str) -> str:
    """The group at the end of a release name (`Title.2020.1080p.WEB-DL-GRP` -> `GRP`), or "" when there is none.
    What follows the last dash only counts when it looks like a group: a name ending in `WEB-DL.H.264` has none."""
    tail = name.rsplit("-", 1)[1].strip() if "-" in name else ""
    return tail if tail and "." not in tail and " " not in tail else ""


def name_rule_problems(cfg: Unit3dConfig, name: str) -> list[str]:
    """Warnings for the tracker's naming rules: banned groups, scene-style characters and a required pattern."""
    problems = []
    group = release_group(name).lower()
    if group and group in {g.strip().lower() for g in cfg.banned_groups if g.strip()}:
        problems.append(f"{cfg.name} no admite releases del grupo «{release_group(name)}».")
    if cfg.scene_names:
        bad = sorted(set(_SCENE_BAD.findall(name)))
        if bad:
            shown = ", ".join("espacio" if c == " " else f"«{c}»" for c in bad[:6])
            problems.append(f"{cfg.name} exige nombres sin espacios ni símbolos raros (solo letras, números, puntos, guiones y guiones bajos): sobran {shown}.")
    if cfg.name_pattern and not re.search(cfg.name_pattern, name):
        problems.append(f"El nombre no cumple el formato que exige {cfg.name} (patrón {cfg.name_pattern}).")
    return problems


_FILE_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_IMAGE_FILE = re.compile(r"\.(?:jpe?g|png|webp|gif|avif)(?:\?.*)?$", re.IGNORECASE)
_IMG_TAG = re.compile(r"\[img=(\d+)\]\s*([^\[\s]+)\s*\[/img\]", re.IGNORECASE)


def bad_file_names(path) -> list[str]:
    """Files and folders of the torrent whose name the tracker refuses: a forbidden character, a trailing dot or space, or a
    name Windows reserves (CON, NUL, COM1...). At most five are listed."""
    found: list[str] = []
    try:
        names = [path.name] + ([p.name for p in path.rglob("*")] if path.is_dir() else [])
    except OSError:
        return found
    for name in names:
        stem = name.split(".")[0].strip().upper()
        if _FILE_BAD.search(name) or name != name.rstrip(". ") or stem in _RESERVED:
            found.append(name)
            if len(found) == 5:
                break
    return found


def screenshot_problems(cfg: Unit3dConfig, release: Release, description: str) -> list[str]:
    """Screenshot links that would show as an empty box, and screenshots at a width other than the tracker's."""
    problems = []
    shown = {u for u in release.screenshot_urls}
    tags = [(int(w), u) for w, u in _IMG_TAG.findall(description) if u in shown]
    if cfg.require_direct_images:
        viewers = sorted({u for u in shown if not _IMAGE_FILE.search(u)})
        if viewers:
            problems.append(f"{cfg.name} necesita el enlace directo a la imagen (acaba en .jpg o .png), no el de la página del visor: "
                            f"{viewers[0]}" + (f" y {len(viewers) - 1} más" if len(viewers) > 1 else "") + ".")
    if cfg.screenshot_width:
        wrong = sorted({w for w, _ in tags if w != cfg.screenshot_width})
        if wrong:
            problems.append(f"Las capturas de la descripción van a [img={wrong[0]}] y {cfg.name} las quiere a [img={cfg.screenshot_width}].")
    return problems


def payload_preview(cfg: Unit3dConfig, release: Release, anonymous: bool) -> dict:
    """What would be sent to this tracker, in words, plus everything that would make it fail."""
    meta = release.meta
    anonymous = effective_anonymous(cfg, anonymous)
    ids, missing = resolve_ids(cfg, meta)
    labels = {"category_id": "Categoría", "type_id": "Tipo", "resolution_id": "Resolución"}
    shown = {"category_id": group_of(cfg.game_groups, meta.platform_key) if meta.kind is MediaKind.GAME else meta.kind.value, "type_id": type_key(cfg, meta) or "—", "resolution_id": meta.resolution or "—"}

    fields = [{"label": "Nombre", "value": tracker_name(cfg, release.name, release), "sent": "name"}]
    game = meta.kind is MediaKind.GAME
    for field in ("category_id", "type_id") if game else ("category_id", "type_id", "resolution_id"):
        sent = str(ids[field]) if field in ids else "sin id"
        fields.append({"label": labels[field], "value": shown[field], "sent": f"{field} = {sent}"})
    fields += [
        {"label": "TMDb", "value": str(meta.tmdb_id or "—"), "sent": f"tmdb = {meta.tmdb_id or 0}"},
        {"label": "IMDb", "value": str(meta.imdb_id or "—"), "sent": f"imdb = {meta.imdb_id or 0}"},
        {"label": "TVDB", "value": str(meta.tvdb_id or "—"), "sent": f"tvdb = {meta.tvdb_id or 0}"},
    ] if not game else [
        {"label": "IGDB", "value": str(meta.igdb_id or "—"), "sent": f"igdb = {meta.igdb_id or 0}"},
        {"label": "Plataforma", "value": meta.platform or "—", "sent": "—"},
    ]
    if meta.kind is MediaKind.TV:
        fields.append({"label": "Contenido", "value": describe_scope(meta), "sent": "—"})
        fields.append({"label": "Temporada / episodio", "value": f"{meta.season or 0} / {meta.episode or 0}",
                       "sent": "season_number, episode_number (episodio 0 = temporada completa)"})
    fields += [
        {"label": "Definición estándar", "value": "sí" if is_standard_definition(meta.resolution) else "no",
         "sent": f"sd = {int(is_standard_definition(meta.resolution))}"},
        {"label": "Anónimo", "value": "sí" if anonymous else "no", "sent": f"anonymous = {int(anonymous)}"},
        {"label": "Release personal", "value": "sí" if cfg.personal_release else "no",
         "sent": f"personal_release = {int(cfg.personal_release)}"},
        {"label": "Descripción",
         "value": f"{len(describe_for(cfg, release, anonymous))} caracteres"
                  + (" (propia de este tracker)" if cfg.name in release.description_overrides else ""),
         "sent": "description"},
    ]
    if not game:
        fields.append({"label": "MediaInfo", "value": f"{len(release.mediainfo_text)} caracteres", "sent": "mediainfo"})

    problems = []
    for field, key in missing:
        problems.append(f"{cfg.name} no tiene id para {labels[field].lower()} «{key or 'vacío'}». "
                        "Corrígelo abajo o añade el id en la configuración del tracker.")
    if game and not cfg.accepts_games():
        problems.append(f"{cfg.name} no está marcado como tracker que admite juegos (Ajustes → Trackers → Editar).")
    if meta.is_pack:
        pass                                                   # a pack has no TMDb / IGDB entry of its own: the tracker is asked without
    elif game and not meta.igdb_id:
        problems.append("Sin ID de IGDB: elige el juego en la revisión o el tracker probablemente rechazará la subida.")
    elif not game and not meta.tmdb_id:
        problems.append("Sin ID de TMDb: el tracker probablemente rechazará la subida.")
    shots = len(release.screenshot_urls)
    if game:
        pass                                                   # a game has no video to capture; its images come from IGDB
    elif cfg.min_screenshots and shots < cfg.min_screenshots:
        problems.append(f"{cfg.name} exige al menos {cfg.min_screenshots} capturas y este release tiene {shots}.")
    elif not shots and not release.description and cfg.name not in release.description_overrides:
        problems.append("No hay capturas ni descripción propia.")
    if cfg.require_imdb and not game and not meta.imdb_id and not meta.is_pack:
        problems.append(f"{cfg.name} exige un ID de IMDb y este release no lo tiene.")
    length = len(describe_for(cfg, release, anonymous))
    if cfg.min_description_chars and length < cfg.min_description_chars:
        problems.append(f"{cfg.name} exige una descripción de al menos {cfg.min_description_chars} caracteres y esta tiene {length}.")
    sent_name = tracker_name(cfg, release.name, release)
    if cfg.max_name_length and len(sent_name) > cfg.max_name_length:
        problems.append(f"{cfg.name} admite nombres de hasta {cfg.max_name_length} caracteres y este tiene {len(sent_name)}.")
    problems += name_rule_problems(cfg, sent_name)
    if uses_name_template(cfg, meta) and not game and not meta.is_pack:
        missing_language = audio_without_language(meta)
        if missing_language:
            problems.append(f"{cfg.name}: la pista de audio {', '.join(map(str, missing_language))} no tiene idioma marcado; sin él el nombre no puede decir qué audios lleva "
                            "y la subida se aplaza.")
        elif not meta.audio_tracks:
            problems.append(f"{cfg.name}: no se han leído las pistas de audio, así que el nombre no lleva idioma. Escríbelo a mano antes de subir.")
        if not meta.year:
            problems.append(f"{cfg.name}: el nombre lleva el año y este release no lo tiene.")
    if cfg.forbidden_file_chars and not game:
        bad = bad_file_names(release.path)
        if bad:
            problems.append(f"{cfg.name} rechaza la subida («Invalid Filenames In Torrent Files!») por estos nombres: " + ", ".join(f"«{b}»" for b in bad) + ".")
    problems += screenshot_problems(cfg, release, describe_for(cfg, release, anonymous))
    return {"name": cfg.name, "fields": fields, "problems": problems}


def effective_anonymous(cfg: Unit3dConfig, anonymous: bool) -> bool:
    return anonymous or cfg.anon


def pick_signature(cfg: Unit3dConfig, anonymous: bool) -> str:
    """Signature for this upload: the personal-release one when enabled, else the regular one.

    A missing personal-release signature falls back to the regular one, so the text never vanishes.
    """
    anonymous = effective_anonymous(cfg, anonymous)
    regular = cfg.anon_signature if anonymous else cfg.signature
    if cfg.personal_release:
        return (cfg.anon_pr_signature if anonymous else cfg.pr_signature) or regular
    return regular


def describe_for(cfg: Unit3dConfig, release: Release, anonymous: bool) -> str:
    """The exact description sent to this tracker; used by the upload and by the preview."""
    return final_description(release, pick_signature(cfg, anonymous), tracker=cfg.name, template=cfg.description_template,
                             width=cfg.screenshot_width, link=cfg.screenshot_links)


_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def _normalise(name: str) -> str:
    return _NON_ALNUM.sub(" ", name.lower()).strip()


def is_duplicate(cfg: Unit3dConfig, release_name: str, release_size: int, item: dict) -> bool:
    """Same release by name similarity, or same TMDb title with a size within the tolerance."""
    attrs = item.get("attributes", {})
    ratio = SequenceMatcher(None, _normalise(attrs.get("name", "")), _normalise(release_name)).ratio() * 100
    if ratio >= cfg.dupe_similarity:
        return True
    their_size = attrs.get("size") or 0
    if cfg.size_tolerance and release_size and their_size:
        return abs(their_size - release_size) / their_size * 100 <= cfg.size_tolerance
    return False


def same_slot(cfg: Unit3dConfig, meta, item: dict) -> bool:
    """Same TMDb title in the same type and resolution (and the same season/episode for a series).

    Trackers hold one release per slot, so a copy under a different name (another language tag, another
    group) still counts as the duplicate. The caller has already searched by TMDb id.
    """
    attrs = item.get("attributes", {})
    if not _same_name(str(attrs.get("type") or ""), type_key(cfg, meta)):
        return False
    if not _same_name(str(attrs.get("resolution") or ""), meta.resolution or ""):
        return False
    if meta.season is not None or meta.episode is not None:
        return (int(attrs.get("season_number") or 0), int(attrs.get("episode_number") or 0)) == (meta.season or 0, meta.episode or 0)
    return True


def _same_name(found: str, ours: str) -> bool:
    """"WEB-DL" = "WEBDL" = "web-dl", and "Movies" = "movie": ignore case, punctuation and a plural s."""
    clean = lambda s: re.sub(r"[^a-z0-9]", "", s.lower()).rstrip("s")   # noqa: E731
    return clean(found) == clean(ours)


def _fresh(params: dict) -> dict:
    """The same search under an address the tracker has not cached: some keep each filter answer for minutes, so a release
    uploaded just before would not show up and go up twice."""
    return {**params, "_": f"{time.time():.3f}"}


def _rejection(body: dict) -> str:
    """Why the tracker said no: its message plus whatever `data` explains it with (UNIT3D puts the fields that failed there)."""
    message, data = str(body.get("message") or ""), body.get("data")
    if isinstance(data, dict):
        data = "; ".join(f"{k}: {' '.join(map(str, v)) if isinstance(v, list) else v}" for k, v in data.items())
    elif isinstance(data, list):
        data = "; ".join(map(str, data))
    detail = str(data or "")[:1000]
    return " — ".join(p for p in (message, detail) if p) or str(body)


def _probe(reachable: bool, authenticated: bool | None, latency_ms: int, message: str, *,
           ids: dict | None = None, ok: bool = False) -> dict:
    return {"ok": ok, "reachable": reachable, "authenticated": authenticated, "latency_ms": latency_ms,
            "message": message, "ids": ids}


def _number(value: object) -> int:
    """An id or count the tracker sent as a number or as text ("125000", "125000.00"); 0 when it is neither."""
    try:
        return int(float(value))  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return 0


class Unit3dTracker(Tracker):
    def __init__(self, cfg: Unit3dConfig, *, client: httpx.AsyncClient | None = None):
        self.cfg = cfg
        self.name = cfg.name
        self._client = client or httpx.AsyncClient(timeout=60)
        self._headers = {"Authorization": f"Bearer {cfg.api_key}", "Accept": "application/json", "User-Agent": "AutoUploadrr"}

    async def aclose(self) -> None:
        await self._client.aclose()

    def announce_url(self) -> str:
        return self.cfg.announce_url

    def source_tag(self) -> str | None:
        return self.cfg.source_tag

    async def check_connection(self) -> dict:
        """Read-only probe of the tracker: does the address answer, does the API key work, and do the ids
        in this tracker's tables match what the tracker itself calls them.

        The id check asks for one torrent of each configured category, type and resolution and compares the
        name the tracker reports for it with the name we use. An id nobody has uploaded under cannot be
        confirmed, which is reported as "unknown" rather than as a mistake.
        """
        started = time.monotonic()

        def took() -> int:
            return int((time.monotonic() - started) * 1000)

        url = f"{self.cfg.base_url}/api/torrents/filter"
        try:
            resp = await self._client.get(url, headers=self._headers, params={"perPage": 1}, timeout=15)
        except httpx.HTTPError as exc:   # the type only: the text of some errors repeats the address
            return _probe(False, None, took(), f"El tracker no responde ({type(exc).__name__})")
        if resp.status_code in (401, 403):
            blocked = "cloudflare" in resp.headers.get("server", "").lower() or "text/html" in resp.headers.get("content-type", "")
            hint = ("Parece un bloqueo del cortafuegos del tracker (Cloudflare o IP no permitida), no de la clave."
                    if blocked else "Revisa la clave en Ajustes.")
            return _probe(True, False, took(), f"La API key fue rechazada (HTTP {resp.status_code}). {hint}")
        if resp.status_code != 200:
            return _probe(True, None, took(), f"Respuesta inesperada (HTTP {resp.status_code}): la URL base puede no ser la de un UNIT3D.")
        try:
            resp.json()
        except ValueError:
            return _probe(True, None, took(), "La respuesta no es JSON: la URL base es incorrecta o hay un cortafuegos delante.")

        ids = await self._check_ids()
        rows = [row for group in ids.values() for row in group]
        wrong = [r for r in rows if r["status"] == "mismatch"]
        unknown = [r for r in rows if r["status"] == "unknown"]
        if wrong:
            message = f"Conexión correcta, pero {len(wrong)} id(s) no coinciden con los del tracker."
        elif unknown:
            message = f"Conexión correcta. {len(unknown)} id(s) no se pudieron confirmar (el tracker no tiene torrents con ese id)."
        else:
            message = "Conexión correcta y todos los ids coinciden."
        return _probe(True, True, took(), message, ids=ids, ok=not wrong)

    async def _check_ids(self) -> dict[str, list[dict]]:
        groups = (
            ("category", self.cfg.category_ids, "categories[]"),
            ("type", self.cfg.type_ids, "types[]"),
            ("resolution", self.cfg.resolution_ids, "resolutions[]"),
        )
        wanted = [(group, key, tracker_id, param) for group, table, param in groups for key, tracker_id in table.items()][:40]
        gate = asyncio.Semaphore(3)   # be gentle: trackers rate-limit their API

        async def one(group: str, key: str, tracker_id: int, param: str) -> tuple[str, dict]:
            found: str | None = None
            async with gate:
                try:
                    resp = await self._client.get(
                        f"{self.cfg.base_url}/api/torrents/filter", headers=self._headers,
                        params={param: tracker_id, "perPage": 1}, timeout=15,
                    )
                    item = (resp.json().get("data") or [None])[0] if resp.status_code == 200 else None
                    found = ((item or {}).get("attributes") or {}).get(group)
                except (httpx.HTTPError, ValueError, AttributeError):
                    found = None
            status = "unknown" if not found else "ok" if _same_name(found, key) else "mismatch"
            return group, {"key": key, "id": tracker_id, "status": status, "found": found}

        out: dict[str, list[dict]] = {"category": [], "type": [], "resolution": []}
        for group, row in await asyncio.gather(*(one(*w) for w in wanted)):
            out[group].append(row)
        return out

    async def find_duplicate(self, release: Release) -> str | None:
        params: dict[str, str | int] = {"perPage": 25}
        game = release.meta.kind is MediaKind.GAME
        if game and release.meta.igdb_id:
            params["igdbId"] = release.meta.igdb_id
        elif release.meta.tmdb_id and not game:
            params["tmdbId"] = release.meta.tmdb_id
        else:
            params["name"] = release.meta.title
        if release.meta.resolution and not game:
            params["resolutions[]"] = self.cfg.resolution_ids.get(release.meta.resolution, "")
        resp = await self._client.get(
            f"{self.cfg.base_url}/api/torrents/filter", headers=self._headers, params=_fresh(params)
        )
        resp.raise_for_status()
        size = content_size(release.path)
        for item in resp.json().get("data", []):
            if is_duplicate(self.cfg, tracker_name(self.cfg, release.name, release), size, item) or (
                release.meta.tmdb_id and not game and same_slot(self.cfg, release.meta, item)
            ):
                return item.get("attributes", {}).get("details_link")
        return None

    async def lookup(self, tmdb_id: int, season: int | None = None) -> list[dict]:
        """Torrents the tracker already has for a TMDb title (optionally one season of a series). Read-only; used before
        anything is prepared, when there is no release yet to compare with."""
        params: dict[str, str | int] = {"perPage": 50, "tmdbId": tmdb_id}
        if season is not None:
            params["seasonNumber"] = season
        resp = await self._client.get(f"{self.cfg.base_url}/api/torrents/filter", headers=self._headers, params=_fresh(params))
        resp.raise_for_status()
        found = []
        for item in resp.json().get("data", []):
            attrs = item.get("attributes", {})
            found.append({
                "name": str(attrs.get("name") or ""), "size": int(attrs.get("size") or 0), "resolution": attrs.get("resolution"),
                "type": attrs.get("type"), "season": attrs.get("season_number"), "episode": attrs.get("episode_number"),
                "seeders": attrs.get("seeders"), "link": attrs.get("details_link"),
            })
        return found

    async def lookup_game(self, igdb_id: int) -> list[dict]:
        """Torrents the tracker already has for an IGDB game. Read-only."""
        resp = await self._client.get(f"{self.cfg.base_url}/api/torrents/filter", headers=self._headers, params=_fresh({"perPage": 50, "igdbId": igdb_id}))
        resp.raise_for_status()
        found = []
        for item in resp.json().get("data", []):
            attrs = item.get("attributes", {})
            found.append({
                "name": str(attrs.get("name") or ""), "size": int(attrs.get("size") or 0), "resolution": attrs.get("resolution"),
                "type": attrs.get("type"), "season": None, "episode": None, "seeders": attrs.get("seeders"), "link": attrs.get("details_link"),
            })
        return found

    async def my_uploads(self, max_pages: int = 5) -> list[dict]:
        """What the configured account has uploaded to the tracker, newest first (up to `max_pages` pages of 100). Read-only."""
        found: list[dict] = []
        for page in range(1, max_pages + 1):
            resp = await self._client.get(f"{self.cfg.base_url}/api/torrents/filter", headers=self._headers,
                                          params={"uploader": self.cfg.username, "perPage": 100, "page": page, "sortField": "created_at", "sortDirection": "desc"})
            resp.raise_for_status()
            data = resp.json().get("data", [])
            for item in data:
                a = item.get("attributes", {})
                found.append({
                    "name": str(a.get("name") or ""), "size": int(a.get("size") or 0), "resolution": a.get("resolution"), "type": a.get("type"),
                    "kind": "tv" if str(a.get("category") or "").lower().startswith("tv") else "movie", "tmdb_id": a.get("tmdb_id") or None,
                    "season": a.get("season_number"), "episode": a.get("episode_number"), "link": a.get("details_link"), "at": a.get("created_at"),
                })
            if len(data) < 100:
                break
        return found

    async def open_requests(self, max_pages: int = 3) -> list[dict]:
        """The requests other members have opened on the tracker and nobody has filled yet, newest first (up to `max_pages` pages of 100). Read-only."""
        kinds = {tracker_id: kind for kind, tracker_id in self.cfg.category_ids.items()}
        found: list[dict] = []
        for page in range(1, max_pages + 1):
            resp = await self._client.get(f"{self.cfg.base_url}/api/requests/filter", headers=self._headers,
                                          params={"filled": 0, "perPage": 100, "page": page})
            resp.raise_for_status()
            data = resp.json().get("data", [])
            for raw in data:
                item = {**raw, **(raw.get("attributes") or {})}   # flat in the docs, wrapped like torrents on some versions
                season = _number(item.get("season_number")) or None
                kind = kinds.get(_number(item.get("category_id"))) or ("tv" if season else "movie")
                req_id = item.get("id")
                found.append({
                    "id": req_id, "name": str(item.get("name") or ""), "kind": "tv" if kind == "tv" else "movie",
                    "tmdb_id": _number(item.get("tmdb") or item.get("tmdb_id")) or None, "season": season,
                    "episode": _number(item.get("episode_number")) or None,
                    "bounty": _number(item.get("bounty")), "claimed": bool(item.get("claimed")),
                    "comment": str(item.get("description") or "").strip()[:2000],
                    "link": f"{self.cfg.base_url}/requests/{req_id}" if req_id else None, "at": item.get("created") or item.get("created_at"),
                })
            if len(data) < 100:
                break
        return found

    def _form(self, release: Release, anonymous: bool) -> dict[str, str]:
        meta = release.meta
        ids, missing = resolve_ids(self.cfg, meta)
        if missing:
            raise ValueError(f"{self.name}: sin id de tracker para {missing[0][1]!r}")
        game = meta.kind is MediaKind.GAME
        form = {
            "name": tracker_name(self.cfg, release.name, release),
            "description": self._description(release, anonymous),
            "mediainfo": "" if game else release.mediainfo_text,
            "category_id": str(ids["category_id"]),
            "type_id": str(ids["type_id"]),
            "tmdb": str(meta.tmdb_id or 0),
            "imdb": str(meta.imdb_id or 0),
            "tvdb": str(meta.tvdb_id or 0),
            "mal": "0",
            "igdb": str(meta.igdb_id or 0),
            "anonymous": "1" if effective_anonymous(self.cfg, anonymous) else "0",
            "stream": "0",
            "sd": "1" if is_standard_definition(meta.resolution) else "0",   # UNIT3D flags 576 lines or fewer as SD
            "personal_release": "1" if self.cfg.personal_release else "0",
        }
        # staff-only flags: newer UNIT3D validates them as required, so they always go, off unless this tracker turns them on
        for flag in ("internal", "featured", "free", "doubleup", "refundable", "sticky"):
            form[flag] = "1" if flag in self.cfg.staff_flags else "0"
        if not game:
            form["resolution_id"] = str(ids["resolution_id"])
        if meta.kind is MediaKind.TV:
            form["season_number"] = str(meta.season or 0)
            form["episode_number"] = str(meta.episode or 0)
        return form

    def _description(self, release: Release, anonymous: bool) -> str:
        return describe_for(self.cfg, release, anonymous)

    def describe(self, release: Release, anonymous: bool = False) -> str:
        return describe_for(self.cfg, release, anonymous)

    async def fetch_torrent(self, result: TrackerResult) -> bytes | None:
        """UNIT3D answers an upload with the download link of its own copy of the torrent (``/torrent/download/<id>.<rsskey>``). Only a link on
        this tracker's own address is followed, and what comes back has to look like a torrent."""
        if not result.url:
            return None
        link, own = urlsplit(result.url), urlsplit(self.cfg.base_url)
        if link.scheme not in ("http", "https") or link.netloc.lower() != own.netloc.lower() or not _DOWNLOAD_LINK.search(link.path):
            return None
        try:
            resp = await self._client.get(result.url, headers={"Accept": "application/x-bittorrent"}, timeout=30, follow_redirects=False)
        except httpx.HTTPError:
            return None
        body = resp.content
        if resp.status_code != 200 or not body.startswith(b"d") or len(body) > MAX_TORRENT_BYTES:
            return None
        return body

    async def upload(self, release: Release, *, anonymous: bool = False) -> TrackerResult:
        if release.torrent_path is None:
            return TrackerResult(tracker=self.name, ok=False, error="el release no tiene archivo .torrent")
        try:
            form = self._form(release, anonymous)
        except ValueError as exc:
            return TrackerResult(tracker=self.name, ok=False, error=str(exc))
        with release.torrent_path.open("rb") as fh:
            resp = await self._client.post(
                f"{self.cfg.base_url}/api/torrents/upload",
                headers=self._headers,
                data=form,
                files={"torrent": (release.torrent_path.name, fh, "application/x-bittorrent")},
            )
        try:
            body = resp.json()
        except ValueError:
            body = None
        if resp.status_code in TRANSIENT_STATUS:   # the pipeline decides whether it is safe to try again
            detail = body.get("message") if isinstance(body, dict) else None
            raise TrackerUnavailable(resp.status_code, str(detail or "el tracker no está disponible"))
        if body is None:
            return TrackerResult(tracker=self.name, ok=False, error=f"HTTP {resp.status_code}: la respuesta no es JSON")
        if resp.status_code == 200 and body.get("success"):
            return TrackerResult(tracker=self.name, ok=True, url=str(body.get("data") or ""))
        return TrackerResult(tracker=self.name, ok=False, error=f"HTTP {resp.status_code}: {_rejection(body)}")
