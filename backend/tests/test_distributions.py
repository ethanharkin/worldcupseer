"""Tests for the distribution math — the foundation every prop model rests on."""

import math

from pytest import approx

from app.models.distributions import (
    negbin_at_least_one,
    poisson_at_least_one,
    poisson_cdf,
    poisson_over,
    poisson_pmf,
    poisson_under,
)


def test_poisson_pmf_known_values():
    assert poisson_pmf(0, 2.0) == approx(math.exp(-2.0))
    assert poisson_pmf(1, 2.0) == approx(2.0 * math.exp(-2.0))
    assert poisson_pmf(3, 1.5) == approx(1.5**3 / 6 * math.exp(-1.5))


def test_poisson_pmf_edges():
    assert poisson_pmf(0, 0.0) == 1.0
    assert poisson_pmf(2, 0.0) == 0.0
    assert poisson_pmf(-1, 2.0) == 0.0


def test_poisson_cdf_sums_to_one_in_limit():
    assert poisson_cdf(40, 3.0) == approx(1.0, abs=1e-9)


def test_poisson_at_least_one():
    assert poisson_at_least_one(0.5) == approx(1 - math.exp(-0.5))
    assert poisson_at_least_one(0.0) == 0.0


def test_poisson_over_under_complement():
    lam = 4.0
    over = poisson_over(1.5, lam)  # P(X >= 2)
    under = poisson_under(1.5, lam)  # P(X <= 1)
    assert over + under == approx(1.0)
    # P(over 1.5) = 1 - e^-4 (1 + 4)
    assert over == approx(1 - math.exp(-4.0) * 5)


def test_negbin_tends_to_poisson_for_large_dispersion():
    nb = negbin_at_least_one(2.0, dispersion=1e6)
    po = poisson_at_least_one(2.0)
    assert nb == approx(po, abs=1e-3)
