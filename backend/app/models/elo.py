"""World Football Elo as a cross-confederation strength anchor.

The rate-based goal model measures each team against its own opponent pool, so a
team that ran up goals against weak confederation rivals looks as strong as one
that scored against elite opposition. Elo is a single global scale, so we use it
to correct the *split* of expected goals between the two teams — without touching
the total, which the rate model + the totals market set on a separate axis.

Pure functions, no I/O. The blend result always lies between the raw and the
Elo-implied values, so the anchor can only nudge, never explode, an estimate.
"""

from __future__ import annotations


def elo_expected_score(
    r_a: float, r_b: float, home_advantage: float = 0.0
) -> float:
    """Standard Elo expectation for side A vs side B, in (0, 1).

    This is A's expected match "score" (1 win / 0.5 draw / 0 loss) — a bounded,
    monotonic measure of how much A is favoured. At a neutral World Cup venue,
    pass home_advantage=0.
    """
    diff = (r_a + home_advantage) - r_b
    return 1.0 / (1.0 + 10.0 ** (-diff / 400.0))


def anchor_goal_split(
    lam_home_raw: float | None,
    lam_away_raw: float | None,
    r_home: float | None,
    r_away: float | None,
    *,
    weight: float,
    home_advantage: float = 0.0,
) -> tuple[float | None, float | None, bool]:
    """Blend the rate-based (home, away) expected-goals pair toward the split Elo
    implies, preserving the total. Returns (lam_home, lam_away, applied).

    Honest about gaps: if either Elo rating is missing, or the weight is zero, or
    the total is non-positive, the raw pair is returned unchanged with
    applied=False — the anchor is a refinement, never a fabricated substitute.
    """
    if lam_home_raw is None or lam_away_raw is None:
        return lam_home_raw, lam_away_raw, False
    if r_home is None or r_away is None:
        return lam_home_raw, lam_away_raw, False
    total = lam_home_raw + lam_away_raw
    if total <= 0:
        return lam_home_raw, lam_away_raw, False
    w = max(0.0, min(1.0, weight))
    if w == 0.0:
        return lam_home_raw, lam_away_raw, False

    share_home = elo_expected_score(r_home, r_away, home_advantage)
    elo_home = total * share_home
    elo_away = total * (1.0 - share_home)
    lam_home = (1.0 - w) * lam_home_raw + w * elo_home
    lam_away = (1.0 - w) * lam_away_raw + w * elo_away
    return lam_home, lam_away, True
