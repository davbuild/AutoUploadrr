from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import cast

from sqlalchemy import create_engine, event
from sqlalchemy.engine import CursorResult, Engine, Result
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import Settings, get_settings


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def init_db(settings: Settings | None = None) -> Engine:
    """(Re)bind the global engine and create tables. Tests call this with a temp data_dir."""
    global _engine, _factory
    settings = settings or get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    # ensure_ascii=False keeps accents readable in stored JSON, so a search for "película" finds them
    _engine = create_engine(
        settings.db_url,
        connect_args={"check_same_thread": False, "timeout": 30},          # wait up to 30 s for a lock instead of 5
        json_serializer=lambda obj: json.dumps(obj, ensure_ascii=False),
    )

    @event.listens_for(_engine, "connect")
    def _pragmas(dbapi_conn, _):  # pragma: no cover - trivial
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.execute("PRAGMA synchronous=NORMAL")      # safe in WAL mode and far fewer disk syncs: the writes pile up on a slow disk otherwise
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    from app import orm  # noqa: F401  (register tables)

    Base.metadata.create_all(_engine)
    _add_missing_columns(_engine)
    _factory = sessionmaker(_engine, expire_on_commit=False)
    return _engine


# Columns added after the first release. create_all() only makes missing tables, so an existing database gets these by hand.
_ADDED_COLUMNS = {
    "jobs": {"priority": "INTEGER NOT NULL DEFAULT 0", "arr_ref": "VARCHAR(80)", "adding": "TEXT", "tmdb_pick": "TEXT",
             "series_mode": "VARCHAR(10) NOT NULL DEFAULT 'auto'", "force_upload": "INTEGER NOT NULL DEFAULT 0",
             "in_library": "INTEGER NOT NULL DEFAULT 0"},
    "users": {"totp_secret": "TEXT", "totp_enabled": "INTEGER NOT NULL DEFAULT 0",
              "totp_last_step": "INTEGER NOT NULL DEFAULT 0", "recovery_codes": "TEXT"},
}


def _add_missing_columns(engine: Engine) -> None:
    with engine.begin() as conn:
        for table, columns in _ADDED_COLUMNS.items():
            have = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
            for name, ddl in columns.items():
                if name not in have:
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")


@contextmanager
def session_scope() -> Iterator[Session]:
    if _factory is None:
        raise RuntimeError("init_db() has not been called")
    session = _factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def affected(result: Result) -> int:
    """How many rows an UPDATE or DELETE touched (the typed Result of `execute` hides rowcount)."""
    return cast(CursorResult, result).rowcount or 0
