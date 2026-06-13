"""Tests for the prop models — correctness of the chain and the honesty rules."""

import math

from pytest import approx

from app.models.context import MatchSetup, OpponentForm, PlayerForm
from app.models.corners import TeamCornerForm, match_corners_prop, team_corners_prop
from app.models.discipline import player_card_prop, player_fouls_prop
from app.models.factors import Baselines
from app.models.goals import (
    anytime_goalscorer,
    expected_match_total_goals,
    first_goalscorer,
)
from app.models.shots import shots_prop, sot_prop


def _setup(minutes=90.0, confirmed=True, baselines=None):
    return MatchSetup(
        baselines=baselines or Baselines(),
        expected_minutes=minutes,
        minutes_confirmed=confirmed,
        neutral=True,
    )


# ── shots ────────────────────────────────────────────────────────────────────


def test_shots_prop_known_lambda_and_probability():
    p = PlayerForm(name="X", matches=30, minutes=2700, shots_per90=4.0)
    out = shots_prop(p, opponent=None, setup=_setup(), line=1.5)
    # 90 min -> factor 1.0; no opponent/baseline -> neutral 1.0; neutral venue 1.0.
    assert out.expected == approx(4.0, abs=1e-6)
    assert out.probability == approx(1 - math.exp(-4.0) * 5, abs=1e-4)
    assert out.insufficient is False


def test_shots_opponent_factor_scales_lambda():
    p = PlayerForm(name="X", matches=30, minutes=2700, shots_per90=4.0)
    opp = OpponentForm(shots_against_per90=15.0)
    setup = _setup(baselines=Baselines(shots_against=10.0))
    out = shots_prop(p, opp, setup, line=1.5)
    # opponent concedes 1.5x average shots -> lambda 4.0 * 1.5 = 6.0
    assert out.expected == approx(6.0, abs=1e-6)
    assert any(f.name == "opponent" and f.applied for f in out.factors)


def test_shots_insufficient_without_rate():
    p = PlayerForm(name="X", matches=30, minutes=2700, shots_per90=None)
    out = shots_prop(p, None, _setup(), 1.5)
    assert out.insufficient is True
    assert out.probability is None


def test_shots_insufficient_without_minutes():
    p = PlayerForm(name="X", matches=30, minutes=2700, shots_per90=4.0)
    out = shots_prop(p, None, _setup(minutes=None), 1.5)
    assert out.insufficient is True
    assert out.probability is None


def test_sot_derives_from_conversion_when_rate_missing():
    p = PlayerForm(name="X", matches=30, minutes=2700, shots_per90=4.0,
                   sot_per90=None, sot_conversion=0.5)
    out = sot_prop(p, None, _setup(), line=0.5)
    assert out.base_rate == approx(2.0, abs=1e-6)
    assert any("derived from shots" in n for n in out.notes)


# ── goals ────────────────────────────────────────────────────────────────────


def test_anytime_goalscorer_uses_xg():
    p = PlayerForm(name="X", matches=30, minutes=2700, xg_per90=0.6, goals_per90=0.9)
    out = anytime_goalscorer(p, None, _setup())
    assert out.expected == approx(0.6, abs=1e-6)  # xG preferred over realised goals
    assert out.probability == approx(1 - math.exp(-0.6), abs=1e-4)


def test_anytime_falls_back_to_goals_with_note():
    p = PlayerForm(name="X", matches=30, minutes=2700, xg_per90=None, goals_per90=0.5)
    out = anytime_goalscorer(p, None, _setup())
    assert out.expected == approx(0.5, abs=1e-6)
    assert any("realised goals" in n for n in out.notes)


def test_first_scorer_share_of_match_goals():
    p = PlayerForm(name="X", matches=30, minutes=2700, xg_per90=0.5)
    out = first_goalscorer(p, None, _setup(), match_total_goal_lambda=2.5)
    share = 0.5 / 2.5
    any_goal = 1 - math.exp(-2.5)
    assert out.probability == approx(share * any_goal, abs=1e-4)


def test_first_scorer_insufficient_without_match_total():
    p = PlayerForm(name="X", matches=30, minutes=2700, xg_per90=0.5)
    out = first_goalscorer(p, None, _setup(), match_total_goal_lambda=None)
    assert out.insufficient is True


def test_expected_match_total_goals():
    b = Baselines(goals_against=1.2)
    total = expected_match_total_goals(1.5, 1.2, 1.0, 1.2, b)
    # both opponent factors = 1.0 (conceding exactly average) -> 1.5 + 1.0
    assert total == approx(2.5, abs=1e-6)


# ── corners ──────────────────────────────────────────────────────────────────


def test_team_corners_expected_and_prob():
    t = TeamCornerForm(team_name="T", corners_for_per90=5.0, matches=30)
    out = team_corners_prop(t, opp_corners_against_per90=None,
                            baselines=Baselines(), line=4.5, match_minutes=90.0)
    assert out.expected == approx(5.0, abs=1e-6)
    assert 0.0 < out.probability < 1.0


def test_match_corners_sums_teams():
    h = TeamCornerForm(team_name="H", corners_for_per90=5.0, matches=30)
    a = TeamCornerForm(team_name="A", corners_for_per90=4.0, matches=30)
    out = match_corners_prop(h, a, None, None, Baselines(), line=9.5, match_minutes=90.0)
    assert out.expected == approx(9.0, abs=1e-6)


# ── discipline ───────────────────────────────────────────────────────────────


def test_player_fouls_prop():
    p = PlayerForm(name="X", matches=30, minutes=2700, fouls_committed_per90=2.0)
    out = player_fouls_prop(p, None, _setup(), line=1.5)
    assert out.expected == approx(2.0, abs=1e-6)
    # baseline-only caveat about the matchup engine is always present
    assert any("matchup engine" in n for n in out.notes)


def test_player_card_referee_neutral_when_no_data():
    p = PlayerForm(name="X", matches=30, minutes=2700, yellow_per90=0.4)
    out = player_card_prop(p, _setup())
    assert out.expected == approx(0.4, abs=1e-6)
    assert any(f.name == "referee" and not f.applied for f in out.factors)


def test_confidence_demoted_when_opponent_factor_missing():
    # High sample but no opponent factor applied -> demoted from 'high'.
    p = PlayerForm(name="X", matches=40, minutes=3600, shots_per90=3.0)
    out = shots_prop(p, opponent=None, setup=_setup(), line=1.5)
    assert out.confidence in {"medium", "low"}  # not 'high'
