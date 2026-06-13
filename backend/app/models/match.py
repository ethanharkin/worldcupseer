"""Match-outcome (1X2) probabilities from each team's expected goals.

Independent-Poisson scoreline grid: P(home win) / P(draw) / P(away win) are the
summed cell probabilities. This lets the match-result (h2h) market — the one the
Odds API actually prices for the World Cup — be compared against the model.

Independence is an approximation (real scorelines are mildly correlated via game
state), but it's a transparent, well-understood baseline; a Dixon-Coles low-score
correction is a future refinement.
"""

from __future__ import annotations

import math

from app.models.distributions import poisson_pmf


def match_outcome_probs(
    lambda_home: float, lambda_away: float, *, max_goals: int = 10
) -> tuple[float, float, float]:
    """Return (P(home win), P(draw), P(away win)) summing to ~1.0."""
    p_home = p_draw = p_away = 0.0
    for i in range(max_goals + 1):
        pi = poisson_pmf(i, lambda_home)
        for j in range(max_goals + 1):
            p = pi * poisson_pmf(j, lambda_away)
            if i > j:
                p_home += p
            elif i == j:
                p_draw += p
            else:
                p_away += p
    return p_home, p_draw, p_away


def btts_yes_prob(lambda_home: float, lambda_away: float) -> float:
    """P(both teams score) under independent Poisson = P(home>=1)·P(away>=1)."""
    return (1.0 - math.exp(-max(0.0, lambda_home))) * (1.0 - math.exp(-max(0.0, lambda_away)))
