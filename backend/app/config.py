from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.clientip import Network, parse_networks


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AUR_", env_file=".env", extra="ignore")

    data_dir: Path = Path("data")
    secret_key: str | None = None  # generated and persisted under data_dir when unset
    token_ttl_minutes: int = 60 * 12
    cors_origins: list[str] = ["http://localhost:5173"]
    workers: int = 2
    # Where files sent from the browser are kept. Default: data_dir / "media".
    upload_dir: Path | None = None
    # Local paths given to "upload existing" jobs must live under one of these.
    media_roots: list[Path] | None = None  # default: the upload folder
    max_upload_gb: float = 50  # biggest file the panel accepts from the browser; 0 = no limit
    rate_limit_per_minute: int = 1200  # API requests one address may make per minute (0 = no ceiling)
    # Reverse proxies whose X-Forwarded-For is believed (addresses or CIDR blocks), so the login limit sees real client addresses.
    trusted_proxies: list[str] = []
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: str | None = None
    seed_defaults: bool = True  # a new installation starts with the settings of presets.py (no account data)

    @field_validator("trusted_proxies")
    @classmethod
    def _valid_proxies(cls, value: list[str]) -> list[str]:
        parse_networks(value)
        return value

    @property
    def trusted_networks(self) -> list[Network]:
        return parse_networks(self.trusted_proxies)

    @property
    def db_url(self) -> str:
        return f"sqlite:///{(self.data_dir / 'app.db').as_posix()}"

    @property
    def upload_root(self) -> Path:
        return self.upload_dir or self.data_dir / "media"

    @property
    def allowed_roots(self) -> list[Path]:
        roots = self.media_roots or [self.upload_root]
        return [r.resolve() for r in roots]

    def resolved_secret(self) -> str:
        if self.secret_key:
            return self.secret_key
        key_file = self.data_dir / ".secret_key"
        if not key_file.exists():
            self.data_dir.mkdir(parents=True, exist_ok=True)
            key_file.write_text(secrets.token_urlsafe(48), encoding="utf-8")
        return key_file.read_text(encoding="utf-8").strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()
