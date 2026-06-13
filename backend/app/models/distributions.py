"""Probability distributions used by the prop models.

Pure functions, no I/O — fully unit-tested. Poisson is the workhorse (counts of
independent-ish events in a match: shots, goals, corners, fouls). Negative
binomial is offered for over-dispersed counts (shots/fouls often have variance >
mean); when a dispersion parameter isn't calibrated we fall back to Poisson.
"""

from __future__ import annotations

import math


def poisson_pmf(k: int, lam: float) -> float:
    """P(X = k) for X ~ Poisson(lam)."""
    if lam < 0:
        raise ValueError("lambda must be >= 0")
    if k < 0:
        return 0.0
    if lam == 0:
        return 1.0 if k == 0 else 0.0
    return math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1))


def poisson_cdf(k: int, lam: float) -> float:
    """P(X <= k) for X ~ Poisson(lam)."""
    if k < 0:
        return 0.0
    total = 0.0
    for i in range(0, k + 1):
        total += poisson_pmf(i, lam)
    return min(1.0, total)


def poisson_at_least_one(lam: float) -> float:
    """P(X >= 1) = 1 - e^{-lam}. The anytime-event probability."""
    if lam <= 0:
        return 0.0
    return 1.0 - math.exp(-lam)


def poisson_over(line: float, lam: float) -> float:
    """P(X > line) for a typical half-line (e.g. 1.5 -> P(X >= 2)).

    For integer lines (whole-number totals) the exact push is not handled here;
    bookmaker prop lines for these markets are half-lines, which this covers
    cleanly. For an integer line we treat 'over' as strictly greater.
    """
    threshold = math.floor(line)
    return max(0.0, 1.0 - poisson_cdf(threshold, lam))


def poisson_under(line: float, lam: float) -> float:
    """P(X < line). Complement of `poisson_over` for half-lines."""
    return 1.0 - poisson_over(line, lam)


def negbin_pmf(k: int, mean: float, dispersion: float) -> float:
    """Negative binomial P(X=k) parameterised by mean and dispersion r (size).

    Variance = mean + mean^2 / r. As r -> inf this tends to Poisson(mean).
    """
    if mean <= 0:
        return 1.0 if k == 0 else 0.0
    if dispersion <= 0:
        raise ValueError("dispersion must be > 0")
    r = dispersion
    p = r / (r + mean)
    return math.exp(
        math.lgamma(k + r) - math.lgamma(r) - math.lgamma(k + 1)
        + r * math.log(p) + k * math.log(1 - p)
    )


def negbin_at_least_one(mean: float, dispersion: float) -> float:
    if mean <= 0:
        return 0.0
    return 1.0 - negbin_pmf(0, mean, dispersion)
