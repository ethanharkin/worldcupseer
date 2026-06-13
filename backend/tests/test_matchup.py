"""Tests for the matchup/duel engine."""

from pytest import approx

from app.models.context import MatchSetup, PlayerForm
from app.models.factors import Baselines
from app.models.matchup import (
    Flank,
    Line,
    build_duels,
    duel_opponent_factor,
    model_duel,
    normalize_position,
)
from app.models.shrinkage import PlayerBaselines


def test_normalize_position():
    assert normalize_position("Left Back")[:2] == (Line.DEF, Flank.LEFT)
    assert normalize_position("Right Wing")[:2] == (Line.FWD, Flank.RIGHT)
    # Wing-back is a defender, not a winger.
    assert normalize_position("Left Wing Back")[:2] == (Line.DEF, Flank.LEFT)
    assert normalize_position("Center Forward")[:2] == (Line.FWD, Flank.CENTER)
    assert normalize_position("Center Defensive Midfield")[:2] == (Line.MID, Flank.CENTER)
    # Unknown -> central midfielder, flagged unrecognised.
    line, flank, ok = normalize_position("Sweeper Libero Wizard")
    assert (line, flank, ok) == (Line.MID, Flank.CENTER, False)


def test_build_duels_mirrors_flanks():
    home = [
        ("H_LB", "Left Back"), ("H_RB", "Right Back"), ("H_CB", "Center Back"),
        ("H_ST", "Center Forward"), ("H_CM", "Center Midfield"),
    ]
    away = [
        ("A_RW", "Right Wing"), ("A_LW", "Left Wing"), ("A_CB", "Center Back"),
        ("A_ST", "Center Forward"), ("A_CM", "Center Midfield"),
    ]
    duels = build_duels(home, away, home_team="H", away_team="A")
    # Away right winger should duel home left-back (mirrored flank).
    wide = [d for d in duels if d.kind == "wide"]
    assert any(d.attacker.name == "A_RW" and d.defender.name == "H_LB" for d in wide)
    assert any(d.attacker.name == "A_LW" and d.defender.name == "H_RB" for d in wide)
    # Central forward duels a centre-back; central mids duel each other.
    assert any(d.kind == "central-attack" for d in duels)
    assert any(d.kind == "central-mid" for d in duels)


def test_duel_opponent_factor_clamped_and_flagged():
    f = duel_opponent_factor(3.0, 1.5)  # raw 2.0 -> clamped to 1.7
    assert f.applied is True
    assert f.value == approx(1.7)
    neutral = duel_opponent_factor(None, 1.5)
    assert neutral.applied is False
    assert neutral.value == 1.0


def test_model_duel_elevates_above_solo():
    # Defender fouls 2.0/90; attacker draws 3.0 vs baseline 1.5 -> factor 1.7.
    defender = PlayerForm(name="D", matches=20, minutes=1800, fouls_committed_per90=2.0,
                          yellow_per90=0.3)
    attacker = PlayerForm(name="A", matches=20, minutes=1800, fouls_drawn_per90=3.0)
    baselines = PlayerBaselines(rates={"fouls_drawn_per90": 1.5})
    setup = MatchSetup(baselines=Baselines(), expected_minutes=90, neutral=True)
    from app.models.matchup import Duel, PlayerSlot
    duel = Duel("wide", PlayerSlot("D", "Left Back"), PlayerSlot("A", "Right Wing"), "H", "A")
    res = model_duel(defender, attacker, baselines, setup, duel)
    assert res.solo_fouls_expected == approx(2.0, abs=1e-6)
    assert res.duel_fouls_expected == approx(2.0 * 1.7, abs=1e-3)  # elevated
    assert res.elevation == approx(0.7, abs=1e-3)
    assert res.defender_fouls.probability > 0
    assert not res.defender_card.insufficient


def test_model_duel_insufficient_without_defender_rate():
    defender = PlayerForm(name="D", matches=20, minutes=1800, fouls_committed_per90=None)
    attacker = PlayerForm(name="A", fouls_drawn_per90=3.0)
    baselines = PlayerBaselines(rates={"fouls_drawn_per90": 1.5})
    setup = MatchSetup(baselines=Baselines(), expected_minutes=90)
    from app.models.matchup import Duel, PlayerSlot
    duel = Duel("wide", PlayerSlot("D", "Left Back"), PlayerSlot("A", "Right Wing"), "H", "A")
    res = model_duel(defender, attacker, baselines, setup, duel)
    assert res.defender_fouls.insufficient is True
    assert res.duel_fouls_expected is None
