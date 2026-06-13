"""Canonical national-team name resolution across data sources.

The Odds API, API-Football, FBref and StatsBomb spell some nations differently
(Czech Republic vs Czechia, Türkiye vs Turkey, DR Congo vs Congo DR, …). Matching
on a raw normalised name therefore misses, leaving duplicate "seeded" fixtures.

`canonical_team_key` maps known variants to one canonical key so all sources join.
Entries map a normalised variant -> the API-Football spelling's key (fixtures are
the join target). Confirmed-from-data entries are marked; the rest are widely
safe equivalences for robustness if a feed's spelling changes.
"""

from __future__ import annotations

from app.ingestion.util import name_key

# variant name_key -> canonical name_key (API-Football spelling)
_ALIASES: dict[str, str] = {
    # confirmed from the 2026 odds-vs-fixtures mismatch
    "cape verde": "cape verde islands",
    "czech republic": "czechia",
    "dr congo": "congo dr",
    "democratic republic of congo": "congo dr",
    "turkey": "turkiye",
    # widely-safe equivalences (no conflict with the current fixture set)
    "united states": "usa",
    "united states of america": "usa",
    "korea republic": "south korea",
    "korea dpr": "north korea",
    "cote d ivoire": "ivory coast",
    "ir iran": "iran",
    "china pr": "china",
    "bosnia and herzegovina": "bosnia herzegovina",
    "bosnia & herzegovina": "bosnia herzegovina",
}


def canonical_team_key(name: str | None) -> str | None:
    """Normalised, alias-resolved team key for cross-source joins."""
    nk = name_key(name)
    if nk is None:
        return None
    return _ALIASES.get(nk, nk)
