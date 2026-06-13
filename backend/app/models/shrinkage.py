"""Empirical-Bayes (Gamma-Poisson) shrinkage of per-90 rates toward a baseline.

Why: a rate measured over a handful of matches is noisy. A player with 4 shots in
one 90-minute cameo isn't truly a 4-shots/90 player; a striker with 0 cards in a
short sample isn't a 0% card risk. Shrinkage pulls small-sample rates toward the
population mean, by an amount that depends on how much we've actually observed.

The math (conjugate Gamma-Poisson posterior mean for a per-90 rate):

    shrunk = (baseline · prior_90s + observed_events) / (prior_90s + exposure_90s)

where exposure_90s = minutes / 90 and prior_90s is the prior strength in
"pseudo-matches". Large exposure → answer ≈ observed rate; tiny exposure → answer
≈ baseline. This is a principled estimate from real data + an explicit prior, not
an invented number — and it directly addresses the low-end under-prediction the
LOO backtest exposed.

Completeness: for an event-complete source (StatsBomb event data) a stat that
never occurred is a *real zero* over real minutes, so it shrinks to a small
positive rate. For an incomplete source (a feed missing a column) a missing rate
stays missing — we never treat "not supplied" as zero.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from app.models.context import PlayerForm

# Default prior strength in 90-minute units (~matches). Exposed/tunable.
DEFAULT_PRIOR_90S = 5.0

# Counting-stat per-90 fields eligible for shrinkage.
_SHRINK_FIELDS = (
    "shots_per90",
    "sot_per90",
    "xg_per90",
    "goals_per90",
    "assists_per90",
    "xa_per90",
    "fouls_committed_per90",
    "fouls_drawn_per90",
    "yellow_per90",
)


@dataclass
class PlayerBaselines:
    """Population per-90 rates (minutes-weighted) used as shrinkage targets."""

    rates: dict[str, float]

    def get(self, field: str) -> float | None:
        return self.rates.get(field)


def compute_player_baselines(player_rates: list, *, complete: bool = True) -> PlayerBaselines:
    """Minutes-weighted population per-90 for each shrinkable field.

    For a complete (event-data) source, players whose rate is None contribute real
    zeros to the numerator and their minutes to the denominator, so the baseline is
    the true population rate. For an incomplete source, only present rates count.
    """
    out: dict[str, float] = {}
    for field in _SHRINK_FIELDS:
        num = 0.0
        den = 0.0
        for r in player_rates:
            minutes = getattr(r, "minutes", None)
            if not minutes or minutes <= 0:
                continue
            exposure = minutes / 90.0
            val = getattr(r, field, None)
            if val is not None:
                num += val * exposure
                den += exposure
            elif complete:
                den += exposure  # observed zero over real minutes
        if den > 0:
            out[field] = round(num / den, 4)
    return PlayerBaselines(rates=out)


def shrink_rate(
    rate: float | None,
    minutes: int | None,
    baseline: float | None,
    *,
    prior_90s: float = DEFAULT_PRIOR_90S,
    complete: bool = True,
) -> float | None:
    """Posterior-mean per-90 rate. Returns None only when truly unknowable."""
    if baseline is None:
        return rate  # nothing to shrink toward — leave the observed value as-is
    if not minutes or minutes <= 0:
        return rate
    exposure = minutes / 90.0
    if rate is not None:
        events = rate * exposure
    elif complete:
        events = 0.0  # real zero over real minutes
    else:
        return None  # source didn't supply it — stay missing
    return round((baseline * prior_90s + events) / (prior_90s + exposure), 4)


def apply_shrinkage(
    player: PlayerForm,
    baselines: PlayerBaselines,
    *,
    prior_90s: float = DEFAULT_PRIOR_90S,
    complete: bool = True,
) -> PlayerForm:
    """Return a copy of `player` with every shrinkable per-90 rate shrunk."""
    updates: dict[str, float | None] = {}
    for field in _SHRINK_FIELDS:
        updates[field] = shrink_rate(
            getattr(player, field),
            player.minutes,
            baselines.get(field),
            prior_90s=prior_90s,
            complete=complete,
        )
    return replace(player, **updates)
