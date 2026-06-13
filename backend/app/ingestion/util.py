"""Shared ingestion helpers: name normalisation + safe numeric coercion."""

from __future__ import annotations

import re
import unicodedata
from typing import Any


def name_key(name: str | None) -> str | None:
    """Normalise a person/team name for cross-source joins.

    Lowercase, strip accents and punctuation, collapse whitespace. This lets us
    match "Kylian Mbappé" (API-Football) to "Kylian Mbappe" (FBref) without a
    fuzzy library. It is deliberately conservative — it does not guess.
    """
    if not name:
        return None
    text = unicodedata.normalize("NFKD", name)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower()
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def to_float(value: Any) -> float | None:
    """Coerce a source value to float, returning None on anything non-numeric.

    Critically returns None (not 0.0) for blanks/NaN so missing data stays missing.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        f = float(value)
        return None if f != f else f  # filter NaN
    s = str(value).strip().replace("%", "")
    if s == "" or s.lower() in {"nan", "none", "null", "-"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def to_int(value: Any) -> int | None:
    f = to_float(value)
    return int(f) if f is not None else None


def per90(total: Any, minutes: Any) -> float | None:
    """Compute a per-90 rate from a total and minutes played.

    Returns None if either input is missing or minutes is zero — we do not
    fabricate a rate from no playing time.
    """
    t = to_float(total)
    m = to_float(minutes)
    if t is None or m is None or m <= 0:
        return None
    return round(t / m * 90.0, 4)
