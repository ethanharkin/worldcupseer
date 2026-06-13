"""Tests for empirical-Bayes shrinkage."""

from dataclasses import dataclass

from pytest import approx

from app.models.context import PlayerForm
from app.models.shrinkage import (
    apply_shrinkage,
    compute_player_baselines,
    shrink_rate,
)


def test_shrink_pulls_small_sample_toward_baseline():
    # Tiny exposure (90 min = 1 ninety-unit) with prior 5 -> mostly baseline.
    shrunk = shrink_rate(rate=4.0, minutes=90, baseline=1.0, prior_90s=5.0)
    # (1.0*5 + 4.0*1) / (5 + 1) = 9/6 = 1.5
    assert shrunk == approx(1.5, abs=1e-6)


def test_shrink_large_sample_stays_near_observed():
    # Big exposure (4500 min = 50 units) dominates the prior.
    shrunk = shrink_rate(rate=4.0, minutes=4500, baseline=1.0, prior_90s=5.0)
    assert shrunk == approx((1.0 * 5 + 4.0 * 50) / 55, abs=1e-4)
    assert shrunk > 3.5  # close to observed 4.0


def test_unobserved_is_real_zero_when_complete():
    # rate None + complete source -> shrinks a real zero toward baseline (positive).
    shrunk = shrink_rate(rate=None, minutes=900, baseline=0.2, prior_90s=5.0, complete=True)
    # (0.2*5 + 0) / (5 + 10) = 1.0/15 (production rounds to 4dp)
    assert shrunk == approx(1.0 / 15, abs=1e-3)
    assert shrunk > 0


def test_unobserved_stays_none_when_incomplete():
    assert shrink_rate(None, 900, 0.2, complete=False) is None


def test_no_baseline_leaves_rate_unchanged():
    assert shrink_rate(4.0, 900, None) == 4.0


@dataclass
class _Row:
    minutes: int | None
    shots_per90: float | None = None
    yellow_per90: float | None = None


def test_compute_baselines_minutes_weighted_with_zeros():
    rows = [
        _Row(minutes=900, shots_per90=4.0),   # 10 units, 40 shots
        _Row(minutes=900, shots_per90=None),  # 10 units, 0 shots (complete -> real zero)
    ]
    b = compute_player_baselines(rows, complete=True)
    # 40 shots / 20 units = 2.0 per 90
    assert b.get("shots_per90") == approx(2.0, abs=1e-6)


def test_compute_baselines_incomplete_ignores_missing():
    rows = [
        _Row(minutes=900, shots_per90=4.0),
        _Row(minutes=900, shots_per90=None),
    ]
    b = compute_player_baselines(rows, complete=False)
    # Only the present row counts -> 4.0
    assert b.get("shots_per90") == approx(4.0, abs=1e-6)


def test_apply_shrinkage_returns_new_form():
    p = PlayerForm(name="X", minutes=90, shots_per90=4.0)
    b = compute_player_baselines(
        [_Row(minutes=9000, shots_per90=1.0)], complete=True
    )
    out = apply_shrinkage(p, b, prior_90s=5.0)
    assert out is not p
    assert out.shots_per90 == approx(1.5, abs=1e-6)
    assert p.shots_per90 == 4.0  # original untouched
