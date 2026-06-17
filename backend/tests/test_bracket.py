"""Tests for the official WC2026 bracket structure + third-place allocation."""

import itertools

from app.models.bracket import (
    KNOCKOUT_PAIRS,
    R32_TEMPLATE,
    ROUND_OF,
    THIRD_SLOTS,
    assign_thirds,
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


def test_assign_thirds_valid_for_all_combinations():
    """For every possible set of 8 qualifying third-place groups (C(12,8)=495),
    the allocation is a perfect matching that respects each slot's allowed groups."""
    allowed = dict(THIRD_SLOTS)
    groups = "ABCDEFGHIJKL"
    for combo in itertools.combinations(groups, 8):
        assignment = assign_thirds(list(combo))
        assert len(assignment) == 8, combo
        # every assigned group is legal for its slot
        for match_no, g in assignment.items():
            assert g in allowed[match_no], (combo, match_no, g)
        # exactly the qualifying groups, each used once
        assert sorted(assignment.values()) == sorted(combo)
        assert len(set(assignment.values())) == 8


def test_assign_thirds_is_deterministic():
    combo = list("ABCDEFGH")
    assert assign_thirds(combo) == assign_thirds(combo)
