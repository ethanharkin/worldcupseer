"""Tests for the LLM layer's pure pieces (no live API calls).

These verify the cache-key behaviour and — critically — that the DATA block fed to
the model contains only real numbers and omits missing ones.
"""

from app.llm.client import _cache_key
from app.llm.summaries import _value_data_block
from app.models.base import AdjustmentFactor, PropProbability
from app.models.value import assess_value, devig_two_way


def test_cache_key_deterministic_and_sensitive():
    a = _cache_key("m", "sys", "user")
    assert a == _cache_key("m", "sys", "user")
    assert a != _cache_key("m2", "sys", "user")
    assert a != _cache_key("m", "sys2", "user")
    assert a != _cache_key("m", "sys", "user2")


def test_value_data_block_contains_real_numbers():
    fair, _u, ovr = devig_two_way(1.90, 1.90)
    a = assess_value(
        market="shots", selection="Messi", model_probability=0.78,
        decimal_odds=1.50, line=1.5, fair_probability=fair, overround=ovr,
        confidence="medium",
    )
    block = _value_data_block(a, None)
    assert "model probability: 0.780" in block
    assert "edge" in block
    assert "Messi" in block
    assert "de-vigged" in block  # devigged path labelled


def test_value_data_block_single_sided_labelled_and_no_overround():
    a = assess_value(
        market="anytime_goalscorer", selection="X", model_probability=0.3,
        decimal_odds=3.0, confidence="low",
    )
    block = _value_data_block(a, None)
    assert "single-sided" in block
    assert "overround" not in block  # None overround omitted entirely


def test_value_data_block_includes_factor_state_and_notes():
    prop = PropProbability(
        market="shots", selection="X", line=1.5, probability=0.7, expected=2.4,
        base_rate=3.0, sample_matches=7, sample_minutes=600,
        factors=[
            AdjustmentFactor("opponent", 1.2, True, "opp 12 vs avg 10"),
            AdjustmentFactor("referee", 1.0, False, "no referee data"),
        ],
        notes=["baseline solo rate"],
    )
    a = assess_value(
        market="shots", selection="X", model_probability=0.7, decimal_odds=1.6,
        line=1.5, confidence="medium",
    )
    block = _value_data_block(a, prop)
    assert "factor opponent = 1.2 (applied" in block
    assert "factor referee = 1.0 (NOT applied" in block
    assert "sample matches: 7" in block
    assert "Poisson mean): 2.4" in block
