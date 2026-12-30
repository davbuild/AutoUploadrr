from __future__ import annotations

from pydantic import BaseModel, Field

from app.arr import ArrConfig
from app.db import session_scope
from app.notify import TelegramConfig
from app.orm import KV
from app.pathmaps import PathMap
from app.presetdata import PRESETS
from app.romm import RommConfig
from app.security import decrypt_json, encrypt_json
from app.uploader.config_import import ImportedConfig
from app.uploader.description import PLACEHOLDERS
from app.uploader.games import DEFAULT_GROUPS, DEFAULT_SKIPPED_VARIANTS, GROUP_LABELS, NOBS_PRESET, PLATFORMS, VARIANTS
from app.uploader.imagehost import IMAGE_HOST_KINDS, ImageHostConfig
from app.uploader.nametemplate import NAME_PLACEHOLDERS, NAME_TEMPLATE_DEFAULTS
from app.uploader.qbit import QbitConfig
from app.uploader.trackers.unit3d import Unit3dConfig

KEY = "app"


class AppSettings(BaseModel):
    tmdb_api_key: str | None = None
    igdb_client_id: str | None = None      # Twitch app used to identify games in IGDB
    igdb_client_secret: str | None = None
    image_hosts: list[ImageHostConfig] = []  # tried in order until one accepts the image
    screenshots: int = Field(default=4, ge=0, le=12)
    screenshot_optimize: bool = True  # smaller PNGs, same pixels (lossless)
    screenshot_tonemap: bool = True  # convert HDR frames to SDR so they do not look washed out
    screenshot_width: int = Field(default=350, ge=100, le=1200)  # [img=N] width in the description
    add_trailer: bool = False  # add the TMDb trailer link to the generated description
    job_retention_days: int = Field(default=0, ge=0, le=3650)  # delete finished jobs older than this; 0 = keep forever
    # Watched folder: anything that lands there becomes a job that waits for your review.
    watch_enabled: bool = False
    watch_dir: str = ""  # a folder inside the media directories
    watch_trackers: list[str] = []  # empty = use default_trackers
    watch_anonymous: bool = False
    watch_dry_run: bool = False
    # Import: a torrent that finishes in this qBittorrent category becomes a job that waits for review.
    qbit_import_enabled: bool = False
    qbit_import_category: str = Field(default="", max_length=60)
    qbit_import_trackers: list[str] = []  # empty = use default_trackers
    tracker_retries: int = Field(default=2, ge=0, le=5)  # repeat a tracker call that fails for a moment; 0 = never
    tracker_retry_delay: int = Field(default=15, ge=1, le=120)  # seconds before the first repeat; doubles each time
    backup_enabled: bool = False  # copy the database once a day into <data>/backups
    backup_keep: int = Field(default=7, ge=1, le=60)  # how many copies to keep
    backup_encrypt: bool = False  # seal every copy with `backup_passphrase`
    backup_passphrase: str | None = Field(default=None, min_length=10, max_length=200)
    hook_path_maps: list[PathMap] = []  # qBittorrent/Radarr/Sonarr path prefix -> ours
    # Queue: pause and a limit of simultaneous uploads (0 = no limit).
    queue_paused: bool = False
    max_uploads: int = Field(default=0, ge=0, le=20)
    min_free_gb: float = Field(default=0, ge=0, le=100000)  # don't accept a browser upload that leaves less free space than this; 0 = off
    default_trackers: list[str] = []  # preselected in the "new job" form
    game_variants_skip: list[str] = list(DEFAULT_SKIPPED_VARIANTS)  # games of these kinds (games.VARIANTS) are kept out of the trackers (RomM still gets them)
    dupe_similarity: int = Field(default=100, ge=50, le=100)  # % name similarity that counts as a duplicate
    size_tolerance: float = Field(default=0, ge=0, le=50)  # % size difference that counts as the same release
    description_template: str = Field(default="", max_length=10_000)  # layout of the generated description for every tracker without its own
    # Name templates for every tracker without its own (see nametemplate.NAME_PLACEHOLDERS); empty = the plain name.
    name_template: str = Field(default="", max_length=400)
    name_template_disc: str = Field(default="", max_length=400)
    name_template_game: str = Field(default="", max_length=400)
    use_global_sigs: bool = False  # when on, the four signatures below replace every tracker's own
    global_sig: str = ""
    global_anon_sig: str = ""
    global_pr_sig: str = ""
    global_anon_pr_sig: str = ""
    qbit: QbitConfig | None = None
    radarr: ArrConfig | None = None      # told about a movie once it is ready
    sonarr: ArrConfig | None = None      # same for a series
    romm: RommConfig | None = None       # the game library
    arr_auto_add: bool = False           # do it by itself when a job starts uploading
    telegram: TelegramConfig = TelegramConfig()
    trackers: list[Unit3dConfig] = []

    def tracker(self, name: str) -> Unit3dConfig | None:
        """The tracker exactly as stored (what the settings screen edits)."""
        return next((t for t in self.trackers if t.name == name), None)

    def effective_tracker(self, name: str) -> Unit3dConfig | None:
        """The tracker as used for a job: global signatures applied and the duplicate rules filled in."""
        raw = self.tracker(name)
        if raw is None:
            return None
        update: dict = {"dupe_similarity": self.dupe_similarity, "size_tolerance": self.size_tolerance}
        if not raw.description_template.strip():
            update["description_template"] = self.description_template
        if raw.use_general_name:
            for field in ("name_template", "name_template_disc", "name_template_game"):
                if not getattr(raw, field).strip():
                    update[field] = getattr(self, field)
        if self.use_global_sigs:
            update.update(
                signature=self.global_sig, anon_signature=self.global_anon_sig,
                pr_signature=self.global_pr_sig, anon_pr_signature=self.global_anon_pr_sig,
            )
        return raw.model_copy(update=update)


def load_settings() -> AppSettings:
    with session_scope() as db:
        row = db.get(KV, KEY)
        if row is None:
            return AppSettings()
        return AppSettings.model_validate(decrypt_json(row.value))


def save_settings(settings: AppSettings) -> None:
    token = encrypt_json(settings.model_dump(mode="json"))
    with session_scope() as db:
        row = db.get(KV, KEY)
        if row is None:
            db.add(KV(key=KEY, value=token))
        else:
            row.value = token


def merge_import(settings: AppSettings, imported: ImportedConfig) -> AppSettings:
    """Fold an imported Uploadrr config into settings; imported values win, unrelated ones stay."""
    merged = settings.model_copy(deep=True)
    if imported.tmdb_api_key:
        merged.tmdb_api_key = imported.tmdb_api_key
    if imported.image_hosts:
        merged.image_hosts = imported.image_hosts
    if imported.qbit:
        merged.qbit = imported.qbit
    for field, value in imported.globals.items():  # only the options the config actually set
        setattr(merged, field, value)
    by_name = {t.name: t for t in merged.trackers}
    for tracker in imported.trackers:
        by_name[tracker.name] = tracker
    merged.trackers = list(by_name.values())
    known = {t.name for t in merged.trackers}
    if imported.default_trackers:
        merged.default_trackers = [n for n in imported.default_trackers if n in known]
    return merged


def masked_view(settings: AppSettings) -> dict:
    """What the API may show: which secrets exist, never their values. Signatures are not secret."""
    qbit = None
    if settings.qbit:
        q = settings.qbit
        qbit = {
            "host": q.host, "port": q.port, "username": q.username, "category": q.category, "tags": q.tags,
            "password_set": bool(q.password), "verify_certificate": q.verify_certificate,
            "content_layout": q.content_layout, "start_paused": q.start_paused, "torrent_storage_dir": q.torrent_storage_dir,
            "seed_ratio_limit": q.seed_ratio_limit, "seed_time_limit": q.seed_time_limit, "seed_action": q.seed_action,
        }
    def arr(c: ArrConfig | None) -> dict | None:
        return None if c is None else {"url": c.url, "api_key_set": bool(c.api_key), "quality_profile_id": c.quality_profile_id,
                                       "rename_before_upload": c.rename_before_upload, "root_folder": c.root_folder, "move_to_library": c.move_to_library, "tag": c.tag, "release_group": c.release_group}

    return {
        "tmdb_configured": bool(settings.tmdb_api_key),
        "game_platforms": [{"key": key, "name": name, "default_group": DEFAULT_GROUPS.get(key, "")} for key, (name, _ids) in PLATFORMS.items()],
        "game_group_labels": GROUP_LABELS, "game_preset": NOBS_PRESET, "stock_ids": PRESETS["unit3d"],
        "game_variants": [{"key": key, "label": label} for key, label, _p in VARIANTS], "game_variants_skip": settings.game_variants_skip,
        "igdb_configured": bool(settings.igdb_client_id and settings.igdb_client_secret),
        "igdb_client_id": settings.igdb_client_id or "",
        "image_hosts": [
            {"kind": h.kind, "api_key_set": bool(h.api_key), "needs_key": IMAGE_HOST_KINDS.get(h.kind, True)}
            for h in settings.image_hosts
        ],
        "screenshots": settings.screenshots,
        "screenshot_width": settings.screenshot_width,
        "screenshot_tonemap": settings.screenshot_tonemap,
        "screenshot_optimize": settings.screenshot_optimize,
        "add_trailer": settings.add_trailer,
        "job_retention_days": settings.job_retention_days,
        "watch_enabled": settings.watch_enabled,
        "watch_dir": settings.watch_dir,
        "watch_trackers": settings.watch_trackers,
        "watch_anonymous": settings.watch_anonymous,
        "watch_dry_run": settings.watch_dry_run,
        "qbit_import_enabled": settings.qbit_import_enabled,
        "qbit_import_category": settings.qbit_import_category,
        "qbit_import_trackers": settings.qbit_import_trackers,
        "hook_path_maps": [m.model_dump() for m in settings.hook_path_maps],
        "queue_paused": settings.queue_paused,
        "max_uploads": settings.max_uploads,
        "min_free_gb": settings.min_free_gb,
        "backup_enabled": settings.backup_enabled,
        "backup_keep": settings.backup_keep,
        "backup_encrypt": settings.backup_encrypt,
        "backup_passphrase_set": bool(settings.backup_passphrase),
        "tracker_retries": settings.tracker_retries,
        "tracker_retry_delay": settings.tracker_retry_delay,
        "default_trackers": settings.default_trackers,
        "dupe_similarity": settings.dupe_similarity,
        "size_tolerance": settings.size_tolerance,
        "description_template": settings.description_template,
        "name_template": settings.name_template, "name_template_disc": settings.name_template_disc, "name_template_game": settings.name_template_game,
        "description_placeholders": PLACEHOLDERS, "name_placeholders": NAME_PLACEHOLDERS, "name_template_defaults": NAME_TEMPLATE_DEFAULTS,
        "use_global_sigs": settings.use_global_sigs,
        "global_sig": settings.global_sig,
        "global_anon_sig": settings.global_anon_sig,
        "global_pr_sig": settings.global_pr_sig,
        "global_anon_pr_sig": settings.global_anon_pr_sig,
        "qbit": qbit,
        "arr_auto_add": settings.arr_auto_add,
        "radarr": arr(settings.radarr),
        "sonarr": arr(settings.sonarr),
        "romm": None if settings.romm is None else {"url": settings.romm.url, "token_set": bool(settings.romm.token),
                                                    "library_path": settings.romm.library_path, "upload_mode": settings.romm.upload_mode,
                                                    "auto_add": settings.romm.auto_add, "move_to_library": settings.romm.move_to_library},
        "telegram": {
            "enabled": settings.telegram.enabled, "token_set": bool(settings.telegram.bot_token),
            "chat_id": settings.telegram.chat_id, "notify_review": settings.telegram.notify_review,
            "notify_done": settings.telegram.notify_done, "notify_failed": settings.telegram.notify_failed,
            "link_base_url": settings.telegram.link_base_url, "interactive": settings.telegram.interactive,
        },
        "trackers": [
            {
                "name": t.name, "base_url": t.base_url, "api_key_set": bool(t.api_key),
                "announce_set": bool(t.announce_url), "personal_release": t.personal_release,
                "anon": t.anon, "min_screenshots": t.min_screenshots,
                "has_signature": bool(t.signature), "has_anon_signature": bool(t.anon_signature), "games": t.accepts_games(),
            }
            for t in settings.trackers
        ],
    }
