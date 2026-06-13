"""Typed inputs to the prop models.

These bundle exactly the data each model needs, decoupled from the ORM so the
models stay pure and unit-testable. The service layer fills them from the DB.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.models.base import AdjustmentFactor, PropProbability
from app.models.factors import Baselines


@dataclass
class PlayerForm:
    """A player's per-90 rates + the sample behind them."""

    name: str
    matches: int | None = None
    minutes: int | None = None  # sample minutes (not expected match minutes)
    shots_per90: float | None = None
    sot_per90: float | None = None
    xg_per90: float | None = None
    goals_per90: float | None = None
    assists_per90: float | None = None
    xa_per90: float | None = None
    fouls_committed_per90: float | None = None
    fouls_drawn_per90: float | None = None
    yellow_per90: float | None = None
    sot_conversion: float | None = None
    stale: bool = False


@dataclass
class OpponentForm:
    """The opposing team's per-90 'against' (and some 'for') rates."""

    shots_against_per90: float | None = None
    goals_against_per90: float | None = None
    xg_against_per90: float | None = None
    corners_against_per90: float | None = None
    fouls_against_per90: float | None = None  # fouls the opponent draws
    yellow_against_per90: float | None = None
    corners_for_per90: float | None = None
    fouls_for_per90: float | None = None
    goals_for_per90: float | None = None
    xg_for_per90: float | None = None
    shots_for_per90: float | None = None


@dataclass
class MatchSetup:
    """Match-level context shared across props."""

    baselines: Baselines
    expected_minutes: float | None = None
    minutes_confirmed: bool = False
    neutral: bool = True
    is_home: bool | None = None
    match_minutes: float = 95.0  # for team/match totals (incl. typical added time)


def note_unapplied(prob: PropProbability) -> None:
    """Append a caveat note for every factor that couldn't be applied."""
    for f in prob.factors:
        if not f.applied:
            prob.add_note(f"factor '{f.name}' not applied: {f.basis}")
