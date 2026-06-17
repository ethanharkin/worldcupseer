"""Tests for the official WC2026 bracket structure + third-place allocation."""

import itertools

from app.models.bracket import (
    KNOCKOUT_PAIRS,
    R32_TEMPLATE,
    ROUND_OF,
    THIRD_SLOTS,
    assign_thirds,
)
from app.models.bracket_thirds import (
    SLOT_WINNER_MATCH,
    SLOT_WINNER_ORDER,
    THIRD_PLACE_TABLE,
)


def test_r32_has_sixteen_matches():
    assert len(R32_TEMPLATE) == 16
    nums = {m for m, _a, _b in R32_TEMPLATE}
    assert nums == set(range(73, 89))


def test_eight_third_place_slots():
    assert len(THIRD_SLOTS) == 8
    # exactly the second slot of the eight "Best 3rd" R32 matches
    assert {m for m, _allowed in THIRD_SLOTS} == {74, 77, 79, 80, 81, 82, 85, 87}


def test_every_match_has_a_round():
    all_matches = {m for m, _a, _b in R32_TEMPLATE} | set(KNOCKOUT_PAIRS)
    for m in all_matches:
        assert m in ROUND_OF
    # 16 + 8 + 4 + 2 + 1 = 31 knockout matches
    assert len(all_matches) == 31


def test_knockout_tree_is_complete():
    # every later-round feed refers to a real earlier match, no orphans
    produced = {m for m, _a, _b in R32_TEMPLATE} | set(KNOCKOUT_PAIRS)
    for match_no, (f1, f2) in KNOCKOUT_PAIRS.items():
        assert f1 in produced and f2 in produced
        assert f1 < match_no and f2 < match_no
    assert 104 in KNOCKOUT_PAIRS  # the final


def test_official_table_complete_and_legal():
    """FIFA's Annex C table covers all 495 combinations, and every published row is a
    legal assignment (each third in its slot's allowed set, the combination used once)."""
    allowed = dict(THIRD_SLOTS)
    expected = {"".join(c) for c in itertools.combinations("ABCDEFGHIJKL", 8)}
    assert set(THIRD_PLACE_TABLE) == expected
    for key, row in THIRD_PLACE_TABLE.items():
        assert len(row) == 8
        for winner, third in zip(SLOT_WINNER_ORDER, row):
            assert third in allowed[SLOT_WINNER_MATCH[winner]], (key, winner, third)
        assert sorted(row) == sorted(key)  # exactly the qualifying groups, once each


def test_assign_thirds_matches_official_table():
    """For every combination, assign_thirds returns FIFA's official row, keyed by the
    correct Round-of-32 match number."""
    for combo in itertools.combinations("ABCDEFGHIJKL", 8):
        row = THIRD_PLACE_TABLE["".join(combo)]
        expected = {
            SLOT_WINNER_MATCH[w]: third for w, third in zip(SLOT_WINNER_ORDER, row)
        }
        assert assign_thirds(list(combo)) == expected


def test_assign_thirds_known_rows():
    """Spot-check against rows transcribed directly from the published table."""
    # Row 1: thirds from E F G H I J K L; slot order 1A,1B,1D,1E,1G,1I,1K,1L.
    a = assign_thirds(list("EFGHIJKL"))
    assert a[SLOT_WINNER_MATCH["A"]] == "E"  # 1A vs 3E
    assert a[SLOT_WINNER_MATCH["E"]] == "F"  # 1E vs 3F
    assert a[SLOT_WINNER_MATCH["L"]] == "K"  # 1L vs 3K


def test_assign_thirds_fallback_handles_incomplete():
    """A non-standard set (not in the table) still yields a legal partial matching."""
    allowed = dict(THIRD_SLOTS)
    assignment = assign_thirds(list("ABCD"))  # only 4 qualifiers
    for match_no, g in assignment.items():
        assert g in allowed[match_no]
    assert len(set(assignment.values())) == len(assignment)
