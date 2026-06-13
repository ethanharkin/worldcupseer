"""Daily request-budget tracking, so we never blow a free-tier cap.

Counts requests per (source, UTC date) in the `api_usage` table. Ingestion code
calls `reserve()` before each external request and stops cleanly when the local
budget is exhausted, recording a 'skipped' IngestionLog rather than hammering the
API into a hard 429.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ApiUsage


class BudgetExceeded(RuntimeError):
    """Raised when the local daily budget for a source is exhausted."""


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def used_today(session: Session, source: str) -> int:
    row = session.execute(
        select(ApiUsage).where(
            ApiUsage.source == source, ApiUsage.usage_date == _today()
        )
    ).scalar_one_or_none()
    return row.count if row else 0


def remaining(session: Session, source: str, budget: int) -> int:
    return max(0, budget - used_today(session, source))


def reserve(session: Session, source: str, budget: int, n: int = 1) -> None:
    """Reserve `n` requests against today's budget or raise BudgetExceeded.

    Commits immediately so the counter survives even if the caller crashes mid-run.
    """
    today = _today()
    row = session.execute(
        select(ApiUsage).where(
            ApiUsage.source == source, ApiUsage.usage_date == today
        )
    ).scalar_one_or_none()
    current = row.count if row else 0
    if current + n > budget:
        raise BudgetExceeded(
            f"{source}: daily budget {budget} would be exceeded "
            f"({current} used, requested {n})"
        )
    if row is None:
        row = ApiUsage(source=source, usage_date=today, count=n)
        session.add(row)
    else:
        row.count = current + n
    session.commit()
