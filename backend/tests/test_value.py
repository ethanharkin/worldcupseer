"""Tests for the value layer: implied prob, de-vig, edge, EV, Kelly."""

from pytest import approx

from app.models.value import (
    assess_value,
    devig_two_way,
    expected_value,
    implied_probability,
    kelly_fraction,
    remove_vig_proportional,
)


def test_implied_probability():
    assert implied_probability(2.0) == approx(0.5)
    assert implied_probability(4.0) == approx(0.25)
    assert implied_probability(1.0) is None
    assert implied_probability(0.5) is None


def test_remove_vig_sums_to_one():
    # Two-way market with overround.
    fair, overround = remove_vig_proportional([1.90, 1.90])
    assert sum(fair) == approx(1.0)
    assert fair[0] == approx(0.5)
    # implied 0.5263 each -> sum 1.0526 -> overround ~0.0526
    assert overround == approx(2 / 1.90 - 1, abs=1e-6)


def test_devig_two_way_asymmetric():
    fair_o, fair_u, ovr = devig_two_way(1.5, 2.5)
    # implied: 0.6667 and 0.4 -> sum 1.0667 -> fair_o = 0.6667/1.0667
    assert fair_o == approx((1 / 1.5) / (1 / 1.5 + 1 / 2.5), abs=1e-6)
    assert fair_o + fair_u == approx(1.0)
    assert ovr == approx((1 / 1.5 + 1 / 2.5) - 1, abs=1e-6)


def test_expected_value():
    assert expected_value(0.5, 2.0) == approx(0.0)  # fair coin at evens
    assert expected_value(0.6, 2.0) == approx(0.2)  # +EV
    assert expected_value(0.4, 2.0) == approx(-0.2)  # -EV


def test_kelly_fraction():
    # p=0.6, odds=2.0 -> b=1, f=(1*0.6-0.4)/1 = 0.2
    assert kelly_fraction(0.6, 2.0) == approx(0.2)
    # -EV never suggests a stake
    assert kelly_fraction(0.4, 2.0) == 0.0


def test_assess_value_flags_positive_edge_after_devig():
    # Model 0.55; market Over 1.90 / Under 1.90 -> fair 0.50 -> edge +0.05.
    a = assess_value(
        market="shots", selection="X", model_probability=0.55,
        decimal_odds=1.90, line=1.5,
        fair_probability=devig_two_way(1.90, 1.90)[0],
        overround=devig_two_way(1.90, 1.90)[2],
        confidence="high", kelly_multiplier=0.25, bankroll=1000.0,
    )
    assert a.devigged is True
    assert a.fair_probability == approx(0.5, abs=1e-6)
    assert a.edge == approx(0.05, abs=1e-4)
    assert a.is_value is True
    assert a.ev_per_unit == approx(0.55 * 1.90 - 1, abs=1e-6)
    # quarter-Kelly stake on a real edge is modest and positive.
    assert a.suggested_stake is not None and 0 < a.suggested_stake < 1000


def test_assess_value_single_sided_not_devigged():
    a = assess_value(
        market="anytime_goalscorer", selection="X", model_probability=0.30,
        decimal_odds=3.0, confidence="medium",
    )
    assert a.devigged is False
    assert a.fair_probability == approx(1 / 3.0, abs=1e-3)  # production rounds to 4dp
    assert any("vig not removed" in n for n in a.notes)


def test_assess_value_negative_edge_no_stake():
    a = assess_value(
        market="shots", selection="X", model_probability=0.30,
        decimal_odds=2.0, fair_probability=0.5, overround=0.05,
        confidence="high", bankroll=1000.0,
    )
    assert a.is_value is False
    assert a.suggested_stake is None  # full Kelly is 0 -> no stake
