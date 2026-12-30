from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Role(str, Enum):
    ADMIN = "admin"
    USER = "user"


class JobStatus(str, Enum):
    QUEUED = "queued"
    PROCESSING = "processing"
    AWAITING_REVIEW = "awaiting_review"
    UPLOADING = "uploading"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"
    ALREADY_ON_TRACKER = "already_on_tracker"   # every chosen tracker already has this title (or season/episode): nothing was uploaded
    DISCARDED = "discarded"                     # a game of a kind kept out of the trackers (beta, proto...): prepared (and in RomM) but not uploaded

    @property
    def finished(self) -> bool:
        return self in {JobStatus.DONE, JobStatus.FAILED, JobStatus.CANCELLED, JobStatus.ALREADY_ON_TRACKER, JobStatus.DISCARDED}


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default=Role.USER.value)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Two-factor login (TOTP). The secret is stored encrypted; recovery codes only as SHA-256 digests of the unused ones.
    totp_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(default=False, server_default="0")
    totp_last_step: Mapped[int] = mapped_column(Integer, default=0, server_default="0")   # newest accepted step: no replays
    recovery_codes: Mapped[list | None] = mapped_column(JSON, nullable=True)


class UserSession(Base):
    """One login. The token carries this id and only works while the row exists, so ending a session is deleting the row."""

    __tablename__ = "user_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ip: Mapped[str] = mapped_column(String(64), default="")
    agent: Mapped[str] = mapped_column(String(200), default="")


class PushSubscription(Base):
    """One browser that asked for Web Push notifications. The endpoint is the address of the browser vendor's push service."""

    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    endpoint: Mapped[str] = mapped_column(String(1000), unique=True)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    agent: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditEntry(Base):
    """Who did what. The address is copied in so the entry survives the user being deleted."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    user_email: Mapped[str] = mapped_column(String(255), default="")
    action: Mapped[str] = mapped_column(String(40), index=True)
    target: Mapped[str] = mapped_column(String(200), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    ip: Mapped[str] = mapped_column(String(64), default="")


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    source: Mapped[str] = mapped_column(Text)  # path of the media
    status: Mapped[str] = mapped_column(String(24), default=JobStatus.QUEUED.value, index=True)
    stage: Mapped[str] = mapped_column(String(24), default="queued")  # what to run next: prepare|publish
    progress: Mapped[int] = mapped_column(Integer, default=0)  # 0-100 of the current stage
    trackers: Mapped[list] = mapped_column(JSON, default=list)
    anonymous: Mapped[bool] = mapped_column(default=False)
    dry_run: Mapped[bool] = mapped_column(default=False)
    review: Mapped[bool] = mapped_column(default=False)
    series_mode: Mapped[str] = mapped_column(String(10), default="auto", server_default="auto")  # a series goes up as: auto | pack | seasons | episodes
    force_upload: Mapped[bool] = mapped_column(default=False, server_default="0")  # upload even where the tracker already has the title
    in_library: Mapped[bool] = mapped_column(default=False, server_default="0")  # the file is already in Radarr/Sonarr/RomM (added from a tracker's library tab): they are not asked to rename, add or move it
    priority: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # -1 low, 0 normal, 1 high
    arr_ref: Mapped[str | None] = mapped_column(String(80), nullable=True)  # "radarr:<tmdb id>:<its own id>": the title registered in Radarr/Sonarr
    tmdb_pick: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {"tmdb_id", "kind"}: the TMDb title chosen when the job was created; used instead of searching
    output_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    release: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # prepared Release, for review/publish
    results: Mapped[list] = mapped_column(JSON, default=list)  # TrackerResult dicts
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    adding: Mapped[list | None] = mapped_column(JSON, nullable=True)  # trackers added to a finished job: the only ones its review is about
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class JobEvent(Base):
    __tablename__ = "job_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # monotonic: used as SSE cursor
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    level: Mapped[str] = mapped_column(String(8), default="info")
    stage: Mapped[str] = mapped_column(String(24), default="")
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ApiToken(Base):
    """A personal API token. Only its SHA-256 digest is stored; `prefix` (first characters) lets the owner tell tokens apart."""

    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    prefix: Mapped[str] = mapped_column(String(12))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WatchSeen(Base):
    """A file or folder the watched-folder scanner already turned into a job, so it is not queued twice.

    The size and modification time are part of the identity: replacing the file with a different one
    under the same name is new work, but re-scanning the same file is not.
    """

    __tablename__ = "watch_seen"

    path: Mapped[str] = mapped_column(Text, primary_key=True)
    size: Mapped[int] = mapped_column(Integer)
    mtime: Mapped[int] = mapped_column(Integer)  # whole seconds
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the job may be deleted later
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class KV(Base):
    """Encrypted key/value store for application settings (API keys, tracker accounts...)."""

    __tablename__ = "kv"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)  # Fernet token
