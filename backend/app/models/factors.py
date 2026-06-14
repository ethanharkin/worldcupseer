"""Adjustment-factor computation — all derived from data, neutral when missing.

A factor is a multiplier on a base rate. The cardinal rule: if the data to
compute it isn't present, the factor is held at neutral (1.0) and flagged
`applied=False`. We never invent an adjustment.

Factors are clamped to a sane range so a tiny, noisy opponent sample can't swing
an estimate wildly — the clamp is explicit and shown in the basis string.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.models.base import AdjustmentFactor

# Opponent multipliers are clamped to avoid extreme swings from small samples.
OPP_FACTOR_MIN = 0.6
OPP_FACTOR_MAX = 1.6


@dataclass
class Baselines:
    """Competition-average per-90 rates, used to normalise opponent strength."""

    shots_against: float | None = None
    goals_against: float | None = None
    xg_against: float | None = None
    corners_against: float | None = None
    fouls_against: float | None = None  # fouls the average team draws from opponents
    yellow_against: float | None = None
    corners_for: float | None = None
    fouls_for: float | None = None
    # Global goals-per-team-per-match reference for the goals model. The simple
    # avg goals_against is biased low when the rate set is a strong subset (WC
    # teams beat weaker qualifier opponents), which inflates expected goals; the
    # geometric mean of avg(for) and avg(against) recovers the true global mean.
    goals_mu: float | None = None


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def opponent_factor(
    opp_metric: float | None,
    baseline: float | None,
    *,
    label: str,
) -> AdjustmentFactor:
    """Opponent strength for a metric, relative to the competition average.

    e.g. for player shots: opp_metric = opponent's shots_against_per90. If the
    opponent concedes more shots than average, the factor is > 1.
    """
    if opp_metric is None or baseline is None or baseline <= 0:
        return AdjustmentFactor(
            name="opponent",
            value=1.0,
            applied=False,
            basis=f"{label}: no opponent/baseline data — held neutral",
        )
    raw = opp_metric / baseline
    val = _clamp(raw, OPP_FACTOR_MIN, OPP_FACTOR_MAX)
    note = "" if val == raw else f" (clamped from {raw:.2f})"
    return AdjustmentFactor(
        name="opponent",
        value=round(val, 4),
        applied=True,
        basis=f"{label}: opp {opp_metric:.2f} vs avg {baseline:.2f}{note}",
    )


def minutes_factor(expected_minutes: float | None, *, confirmed: bool) -> AdjustmentFactor:
    """Scale a per-90 rate by expected minutes / 90.

    `confirmed` distinguishes minutes from a confirmed lineup (trustworthy) from
    an assumed value (e.g. 'regular starter -> 90'); the distinction flows into
    the confidence band and notes.
    """
    if expected_minutes is None or expected_minutes <= 0:
        return AdjustmentFactor(
            name="minutes",
            value=0.0,
            applied=False,
            basis="no expected minutes — probability cannot be scaled",
        )
    val = expected_minutes / 90.0
    src = "confirmed lineup" if confirmed else "assumed (rotation risk)"
    return AdjustmentFactor(
        name="minutes",
        value=round(val, 4),
        applied=True,
        basis=f"{expected_minutes:.0f} min / 90 — {src}",
    )


def venue_factor(neutral: bool, is_home: bool | None) -> AdjustmentFactor:
    """Venue/crowd skew. At a World Cup most games are neutral-site.

    Modest, deliberately small effect — and only a real (host) home gets a bump,
    so we don't apply a blanket home boost that doesn't exist at a neutral tourney.
    """
    if neutral or is_home is None:
        return AdjustmentFactor(
            name="venue",
            value=1.0,
            applied=True,
            basis="neutral venue — no home advantage applied",
        )
    val = 1.05 if is_home else 0.98
    return AdjustmentFactor(
        name="venue",
        value=val,
        applied=True,
        basis="host nation home tie" if is_home else "opponent at host venue",
    )


def compute_baselines(team_rates: list) -> Baselines:
    """Average the relevant per-90 metrics across a competition's TeamRate rows."""

    def avg(attr: str) -> float | None:
        vals = [getattr(r, attr) for r in team_rates if getattr(r, attr) is not None]
        return round(sum(vals) / len(vals), 4) if vals else None

    gf, ga = avg("goals_for_per90"), avg("goals_against_per90")
    # Geometric mean recovers the true global goals-per-team-per-match even when the
    # rate set is a strong subset (avg_for high, avg_against low). Falls back to ga.
    goals_mu = round((gf * ga) ** 0.5, 4) if (gf and ga and gf > 0 and ga > 0) else ga

    return Baselines(
        shots_against=avg("shots_against_per90"),
        goals_against=ga,
        xg_against=avg("xg_against_per90"),
        corners_against=avg("corners_against_per90"),
        fouls_against=avg("fouls_against_per90"),
        yellow_against=avg("yellow_against_per90"),
        corners_for=avg("corners_for_per90"),
        fouls_for=avg("fouls_for_per90"),
        goals_mu=goals_mu,
    )
