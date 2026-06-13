"""Tests for the 1X2 match-outcome model."""

import math

from pytest import approx

from app.models.match import match_outcome_probs


def test_probabilities_sum_to_one():
    p_home, p_draw, p_away = match_outcome_probs(1.5, 1.2)
    assert p_home + p_draw + p_away == approx(1.0, abs=1e-6)


def test_symmetry_equal_lambdas():
    p_home, p_draw, p_away = match_outcome_probs(1.3, 1.3)
    assert p_home == approx(p_away, abs=1e-9)  # equal strength -> symmetric
    assert p_draw > 0


def test_stronger_home_wins_more():
    p_home, _p_draw, p_away = match_outcome_probs(2.5, 0.7)
    assert p_home > p_away
    assert p_home > 0.6


def test_draw_dominates_at_low_scoring():
    # Very low expected goals -> 0-0 common -> draw is the single most likely.
    p_home, p_draw, p_away = match_outcome_probs(0.2, 0.2)
    assert p_draw > p_home and p_draw > p_away
    # P(draw) >= P(0-0) = e^-0.4
    assert p_draw >= math.exp(-0.4) - 1e-9
