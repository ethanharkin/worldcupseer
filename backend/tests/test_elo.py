"""Tests for the Elo cross-confederation anchor (pure functions, honesty rule)."""

from __future__ import annotations

from app.models.elo import anchor_goal_split, elo_expected_score


def test_equal_ratings_give_even_expectation():
    assert elo_expected_score(1800, 1800) == 0.5


def test_stronger_team_favoured_and_bounded():
    hi = elo_expected_score(2000, 1500)
    lo = elo_expected_score(1500, 2000)
    assert 0.5 < hi < 1.0
    assert 0.0 < lo < 0.5
    assert abs((hi + lo) - 1.0) < 1e-9  # symmetric


def test_home_advantage_shifts_expectation_up():
    base = elo_expected_score(1800, 1800)
    with_ha = elo_expected_score(1800, 1800, home_advantage=100)
    assert with_ha > base


def test_anchor_preserves_total():
    lh, la, applied = anchor_goal_split(1.25, 1.96, 1520, 1800, weight=0.5)
    assert applied is True
    assert abs((lh + la) - (1.25 + 1.96)) < 1e-9


def test_anchor_shifts_toward_stronger_team():
    # Weak home (Haiti-like) vs strong away (Scotland-like): the split should move
    # goal share away from the weaker side relative to the raw rates.
    raw_home, raw_away = 1.25, 1.96
    lh, la, applied = anchor_goal_split(raw_home, raw_away, 1520, 1800, weight=0.5)
    assert applied is True
    assert lh < raw_home  # weaker team's expectation pulled down
    assert la > raw_away  # stronger team's expectation pulled up


def test_blend_result_lies_between_raw_and_elo_extreme():
    # With weight=1 the result is the pure Elo split; it must still sum to total
    # and never go negative.
    total = 3.0
    lh, la, applied = anchor_goal_split(1.5, 1.5, 2000, 1400, weight=1.0)
    assert applied is True
    assert lh > la
    assert lh >= 0 and la >= 0
    assert abs((lh + la) - total) < 1e-9


def test_missing_elo_skips_anchor():
    lh, la, applied = anchor_goal_split(1.25, 1.96, None, 1800, weight=0.5)
    assert applied is False
    assert (lh, la) == (1.25, 1.96)


def test_zero_weight_skips_anchor():
    lh, la, applied = anchor_goal_split(1.25, 1.96, 1520, 1800, weight=0.0)
    assert applied is False
    assert (lh, la) == (1.25, 1.96)


def test_none_lambda_passthrough():
    lh, la, applied = anchor_goal_split(None, 1.96, 1520, 1800, weight=0.5)
    assert applied is False
    assert lh is None
