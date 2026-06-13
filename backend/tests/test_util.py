"""Tests for ingestion helpers — especially the 'never fabricate' guarantees."""

from app.ingestion.util import name_key, per90, to_float, to_int


def test_name_key_strips_accents_and_punct():
    assert name_key("Kylian Mbappé") == "kylian mbappe"
    assert name_key("O'Brien-Smith") == "o brien smith"
    assert name_key("  Son   Heung-min ") == "son heung min"
    assert name_key(None) is None
    assert name_key("") is None


def test_to_float_returns_none_not_zero_for_missing():
    # The core honesty guarantee: blanks/NaN/garbage -> None, never 0.0
    assert to_float(None) is None
    assert to_float("") is None
    assert to_float("nan") is None
    assert to_float("-") is None
    assert to_float("n/a") is None
    assert to_float(float("nan")) is None
    # Booleans are not numbers here.
    assert to_float(True) is None
    # Real values parse.
    assert to_float("2.5") == 2.5
    assert to_float("45%") == 45.0
    assert to_float(3) == 3.0


def test_to_int():
    assert to_int("12") == 12
    assert to_int(None) is None
    assert to_int("3.9") == 3


def test_per90_requires_minutes():
    assert per90(5, 900) == 0.5
    # No fabrication from zero/None minutes.
    assert per90(5, 0) is None
    assert per90(5, None) is None
    assert per90(None, 900) is None
