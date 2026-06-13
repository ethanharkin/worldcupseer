"""Data-freshness and confidence helpers.

Two honesty primitives the whole UI leans on:
- `freshness_for(fetched_at)`: how stale a number is, in human terms.
- `confidence_from_sample(...)`: a coarse low/medium/high band derived from sample
  size (matches/minutes) and staleness. A probability built on 4 matches is not the
  same as one built on three seasons, and this makes that explicit and queryable.

Neither invents data; both describe data that exists.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass
class Freshness:
    fetched_at: datetime | None
    age_seconds: float | None
    label: str  # e.g. "live", "12m ago", "3d ago", "unknown"
    is_stale: bool


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def freshness_for(fetched_at: datetime | None, stale_after_s: float = 3600) -> Freshness:
    if fetched_at is None:
        return Freshness(None, None, "unknown", True)
    now = datetime.now(timezone.utc)
    age = (now - _ensure_utc(fetched_at)).total_seconds()
    return Freshness(
        fetched_at=fetched_at,
        age_seconds=age,
        label=_humanize(age),
        is_stale=age > stale_after_s,
    )


def _humanize(seconds: float) -> str:
    if seconds < 90:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    return f"{int(seconds // 86400)}d ago"


# Confidence bands. Tunable thresholds, exposed so they can be inspected.
CONFIDENCE_MIN_MATCHES_MED = 10
CONFIDENCE_MIN_MATCHES_HIGH = 25
CONFIDENCE_MIN_MINUTES_MED = 600
CONFIDENCE_MIN_MINUTES_HIGH = 1800


def confidence_from_sample(
    matches: int | None,
    minutes: int | None,
    *,
    stale: bool = False,
) -> str:
    """Return 'insufficient' | 'low' | 'medium' | 'high' from sample size.

    'insufficient' means there is not enough data to model this honestly — the UI
    should show that rather than a number.
    """
    if not matches and not minutes:
        return "insufficient"
    m = matches or 0
    mins = minutes or 0
    if m >= CONFIDENCE_MIN_MATCHES_HIGH or mins >= CONFIDENCE_MIN_MINUTES_HIGH:
        band = "high"
    elif m >= CONFIDENCE_MIN_MATCHES_MED or mins >= CONFIDENCE_MIN_MINUTES_MED:
        band = "medium"
    elif m > 0 or mins > 0:
        band = "low"
    else:
        return "insufficient"
    # Stale data caps confidence one notch down.
    if stale and band == "high":
        return "medium"
    if stale and band == "medium":
        return "low"
    return band
