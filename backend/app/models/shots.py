"""Shots and shots-on-target prop models.

expected = per90_rate × (expected_minutes / 90) × opponent_factor × venue_factor
P(over line) from Poisson(expected).
"""

from __future__ import annotations

from app.models.base import PropProbability, derive_confidence, insufficient
from app.models.context import MatchSetup, OpponentForm, PlayerForm, note_unapplied
from app.models.distributions import poisson_over
from app.models.factors import minutes_factor, opponent_factor, venue_factor


def shots_prop(
    player: PlayerForm,
    opponent: OpponentForm | None,
    setup: MatchSetup,
    line: float = 1.5,
) -> PropProbability:
    market = "shots"
    if player.shots_per90 is None:
        return insufficient(
            market, player.name, "no shots-per-90 rate available",
            line=line, sample_matches=player.matches, sample_minutes=player.minutes,
        )

    mf = minutes_factor(setup.expected_minutes, confirmed=setup.minutes_confirmed)
    if not mf.applied:
        return insufficient(
            market, player.name, "no expected minutes — cannot scale the rate",
            line=line, sample_matches=player.matches, sample_minutes=player.minutes,
        )
    of = opponent_factor(
        opponent.shots_against_per90 if opponent else None,
        setup.baselines.shots_against,
        label="shots conceded",
    )
    vf = venue_factor(setup.neutral, setup.is_home)

    lam = player.shots_per90 * mf.value * of.value * vf.value
    prob = poisson_over(line, lam)

    out = PropProbability(
        market=market,
        selection=player.name,
        line=line,
        probability=round(prob, 4),
        expected=round(lam, 3),
        base_rate=player.shots_per90,
        factors=[mf, of, vf],
        sample_matches=player.matches,
        sample_minutes=player.minutes,
        confidence=derive_confidence(
            player.matches, player.minutes, [mf, of, vf], stale=player.stale
        ),
    )
    note_unapplied(out)
    return out


def sot_prop(
    player: PlayerForm,
    opponent: OpponentForm | None,
    setup: MatchSetup,
    line: float = 0.5,
) -> PropProbability:
    """Shots on target. Uses sot_per90 if present, else shots × conversion."""
    market = "shots_on_target"

    base = player.sot_per90
    basis_note = None
    if base is None:
        if player.shots_per90 is not None and player.sot_conversion is not None:
            base = player.shots_per90 * player.sot_conversion
            basis_note = "sot_per90 missing — derived from shots × SoT conversion"
        else:
            return insufficient(
                market, player.name, "no SoT rate or conversion available",
                line=line, sample_matches=player.matches, sample_minutes=player.minutes,
            )

    mf = minutes_factor(setup.expected_minutes, confirmed=setup.minutes_confirmed)
    if not mf.applied:
        return insufficient(
            market, player.name, "no expected minutes — cannot scale the rate",
            line=line, sample_matches=player.matches, sample_minutes=player.minutes,
        )
    # No team SoT-against rate is ingested; use shots-conceded as a proxy, noted.
    of = opponent_factor(
        opponent.shots_against_per90 if opponent else None,
        setup.baselines.shots_against,
        label="opp shots conceded (SoT proxy)",
    )
    vf = venue_factor(setup.neutral, setup.is_home)

    lam = base * mf.value * of.value * vf.value
    prob = poisson_over(line, lam)

    out = PropProbability(
        market=market,
        selection=player.name,
        line=line,
        probability=round(prob, 4),
        expected=round(lam, 3),
        base_rate=round(base, 4),
        factors=[mf, of, vf],
        sample_matches=player.matches,
        sample_minutes=player.minutes,
        confidence=derive_confidence(
            player.matches, player.minutes, [mf, of, vf], stale=player.stale
        ),
    )
    if basis_note:
        out.add_note(basis_note)
    note_unapplied(out)
    return out
