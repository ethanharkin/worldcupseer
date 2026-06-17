"""Official 2026 FIFA World Cup knockout bracket structure (pure data + logic).

The 48-team format: 12 groups (A–L), top two of each plus the eight best
third-placed teams make the Round of 32, then a fixed single-elimination tree to
the final. The slot template below is FIFA's official one (match numbers 73–104);
the per-slot "allowed third-place groups" sets are taken from the published bracket.

The one piece FIFA distributes as a 495-row lookup table — *which* qualifying third
goes to *which* of the eight winner slots — is used here verbatim from FIFA's Annex C
(`bracket_thirds.THIRD_PLACE_TABLE`), so the matchups match the official bracket
exactly. A deterministic constraint-respecting matching is kept only as a fallback for
non-standard inputs (e.g. fewer than eight qualifiers from incomplete data).

Pure module: no DB, no randomness. The simulation service consumes these tables.
"""

from __future__ import annotations

from app.models.bracket_thirds import (
    SLOT_WINNER_MATCH,
    SLOT_WINNER_ORDER,
    THIRD_PLACE_TABLE,
)

# A slot in a Round-of-32 match is one of:
#   ("W", "A")  -> winner of group A
#   ("R", "A")  -> runner-up of group A
#   ("T", frozenset({...}))  -> best third-placed team from one of these groups
R32_TEMPLATE: list[tuple[int, tuple, tuple]] = [
    (73, ("R", "A"), ("R", "B")),
    (74, ("W", "E"), ("T", frozenset("ABCDF"))),
    (75, ("W", "F"), ("R", "C")),
    (76, ("W", "C"), ("R", "F")),
    (77, ("W", "I"), ("T", frozenset("CDFGH"))),
    (78, ("R", "E"), ("R", "I")),
    (79, ("W", "A"), ("T", frozenset("CEFHI"))),
    (80, ("W", "L"), ("T", frozenset("EHIJK"))),
    (81, ("W", "D"), ("T", frozenset("BEFIJ"))),
    (82, ("W", "G"), ("T", frozenset("AEHIJ"))),
    (83, ("R", "K"), ("R", "L")),
    (84, ("W", "H"), ("R", "J")),
    (85, ("W", "B"), ("T", frozenset("EFGIJ"))),
    (86, ("W", "J"), ("R", "H")),
    (87, ("W", "K"), ("T", frozenset("DEIJL"))),
    (88, ("R", "D"), ("R", "G")),
]

# Later rounds: each match's two feeds are the winners of two earlier matches.
KNOCKOUT_PAIRS: dict[int, tuple[int, int]] = {
    # Round of 16
    89: (74, 77),
    90: (73, 75),
    91: (76, 78),
    92: (79, 80),
    93: (83, 84),
    94: (81, 82),
    95: (86, 88),
    96: (85, 87),
    # Quarter-finals
    97: (89, 90),
    98: (93, 94),
    99: (91, 92),
    100: (95, 96),
    # Semi-finals
    101: (97, 98),
    102: (99, 100),
    # Final
    104: (101, 102),
}

# Round label + display order for every match number.
ROUND_OF: dict[int, str] = {}
for _m, _a, _b in R32_TEMPLATE:
    ROUND_OF[_m] = "R32"
for _m in (89, 90, 91, 92, 93, 94, 95, 96):
    ROUND_OF[_m] = "R16"
for _m in (97, 98, 99, 100):
    ROUND_OF[_m] = "QF"
for _m in (101, 102):
    ROUND_OF[_m] = "SF"
ROUND_OF[104] = "F"

ROUND_NAMES = {
    "R32": "Round of 32",
    "R16": "Round of 16",
    "QF": "Quarter-finals",
    "SF": "Semi-finals",
    "F": "Final",
}
ROUND_ORDER = ["R32", "R16", "QF", "SF", "F"]

# The eight Round-of-32 matches whose second slot is filled by a third-placed team,
# each with the set of groups its third may come from (from R32_TEMPLATE).
THIRD_SLOTS: list[tuple[int, frozenset]] = [
    (m, s2[1]) for (m, _s1, s2) in R32_TEMPLATE if s2[0] == "T"
]


def assign_thirds(third_groups: list[str]) -> dict[int, str]:
    """Map each qualifying third-placed group letter to a Round-of-32 match number.
    Returns {match_no: group_letter}.

    Uses FIFA's official Annex C table when exactly the standard eight groups qualify
    (the common case), so the bracket matches the real tournament exactly. Falls back
    to a deterministic constraint-respecting matching for any non-standard input (e.g.
    fewer than eight qualifiers from incomplete group data)."""
    groups = sorted(set(third_groups))
    row = THIRD_PLACE_TABLE.get("".join(groups)) if len(groups) == 8 else None
    if row is not None:
        return {
            SLOT_WINNER_MATCH[w]: third for w, third in zip(SLOT_WINNER_ORDER, row)
        }
    return _match_thirds(groups)


def _match_thirds(groups: list[str]) -> dict[int, str]:
    """Fallback: deterministic bipartite matching (Kuhn's augmenting paths) of third
    groups to slots respecting each slot's allowed-group set. Groups that cannot be
    placed are omitted. Used only when the official table doesn't apply."""
    # slot match_no -> assigned group; group -> slot match_no
    slot_to_group: dict[int, str] = {}

    def try_assign(group: str, blocked: set[int]) -> bool:
        for match_no, allowed in THIRD_SLOTS:
            if group in allowed and match_no not in blocked:
                blocked.add(match_no)
                taken = slot_to_group.get(match_no)
                if taken is None or try_assign(taken, blocked):
                    slot_to_group[match_no] = group
                    return True
        return False

    for g in groups:
        try_assign(g, set())
    return slot_to_group
