"""Helper to record IngestionLog rows consistently across sources."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from collections.abc import Iterator
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.db.models import IngestionLog

logger = logging.getLogger("worldcupseer.ingestion")


@dataclass
class RunResult:
    rows_written: int = 0
    requests_used: int = 0
    status: str = "ok"
    message: str | None = None


@contextmanager
def ingestion_run(
    session: Session, source: str, endpoint: str
) -> Iterator[RunResult]:
    """Context manager that always writes an IngestionLog row.

    On an unhandled exception it records status='error' with the message and
    re-raises. Callers mutate the yielded RunResult to report rows/requests.
    """
    result = RunResult()
    try:
        yield result
    except Exception as exc:  # noqa: BLE001 — we log then re-raise
        result.status = "error"
        result.message = f"{type(exc).__name__}: {exc}"
        logger.warning("ingestion %s/%s failed: %s", source, endpoint, result.message)
        _write(session, source, endpoint, result)
        raise
    else:
        _write(session, source, endpoint, result)
        logger.info(
            "ingestion %s/%s: %s rows=%d reqs=%d",
            source, endpoint, result.status, result.rows_written, result.requests_used,
        )


def _write(session: Session, source: str, endpoint: str, result: RunResult) -> None:
    session.add(
        IngestionLog(
            source=source,
            endpoint=endpoint,
            status=result.status,
            rows_written=result.rows_written,
            requests_used=result.requests_used,
            message=result.message,
        )
    )
    session.commit()
