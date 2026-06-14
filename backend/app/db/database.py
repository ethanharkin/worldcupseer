"""SQLAlchemy engine + session factory for the local SQLite store."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

_settings = get_settings()


def _ensure_sqlite_dir(url: str) -> None:
    """Create the parent directory of a sqlite file so the path works regardless
    of the current working directory (the .env DATABASE_URL may be relative)."""
    if not url.startswith("sqlite"):
        return
    path = url.split(":///", 1)[-1]
    if path and path != ":memory:":
        Path(path).resolve().parent.mkdir(parents=True, exist_ok=True)


_ensure_sqlite_dir(_settings.database_url)

# check_same_thread=False so FastAPI's threadpool can share the engine.
engine = create_engine(
    _settings.database_url,
    echo=False,
    future=True,
    connect_args={"check_same_thread": False}
    if _settings.database_url.startswith("sqlite")
    else {},
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    """Enable WAL + foreign keys for a local single-user store."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def init_db() -> None:
    """Create all tables. Safe to call repeatedly (idempotent)."""
    from app.db import models  # noqa: F401  (register mappers)
    from app.db.models import Base

    Base.metadata.create_all(bind=engine)
    _migrate_columns()


# Columns added to existing tables after first release. create_all only creates
# missing tables, not missing columns, so add them by hand (idempotent). A real
# migration tool would be overkill for this single-user local store.
_ADDED_COLUMNS = {
    "bets": [
        ("closing_odds", "FLOAT"),
        ("closing_fair_probability", "FLOAT"),
        ("clv", "FLOAT"),
    ],
}


def _migrate_columns() -> None:
    with engine.begin() as conn:
        for table, cols in _ADDED_COLUMNS.items():
            existing = {
                row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")
            }
            if not existing:
                continue  # table doesn't exist (create_all should have made it)
            for name, decl in cols:
                if name not in existing:
                    conn.exec_driver_sql(
                        f"ALTER TABLE {table} ADD COLUMN {name} {decl}"
                    )


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transactional session for scripts/ingestion. Commits or rolls back."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_session() -> Iterator[Session]:
    """FastAPI dependency — read-mostly request session."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
