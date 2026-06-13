"""Fouls and cards prop models — baseline (individual-rate) versions.

IMPORTANT: these are the *baseline* discipline models from individual and team
rates. The matchup engine (Phase 3) elevates them via positional duels — e.g. a
high-foul left-back against a high-fouls-drawn right winger raises that duel's
foul/card expectation above either player's solo rate. Until then, these run on
solo rates and a referee factor that is held neutral (no referee data ingested
yet), which is flagged on every output rather than silently assumed.
"""

from __future__ import annotations

from app.models.base import (
    AdjustmentFactor,
    PropProbability,
    derive_confidence,
    insufficient,
)
from app.models.context import MatchSetup, OpponentForm, PlayerForm, note_unapplied
from app.models.distributions import poisson_at_least_one, poisson_over
from app.models.factors import minutes_factor, opponent_factor, venue_factor


def _referee_factor(strictness: float | None, baseline: float | None) -> AdjustmentFactor:
    """Referee strictness (cards/game vs avg). Neutral until ref data is ingested."""
    if strictness is None or baseline is None or baseline <= 0:
        return AdjustmentFactor(
            name="referee",
            value=1.0,
            applied=False,
            basis="no referee data — strictness held neutral",
        )
    return AdjustmentFactor(
        name="referee",
        value=round(strictness / baseline, 4),
        applied=True,
        basis=f"ref {strictness:.2f} cards/game vs avg {baseline:.2f}",
    )


def player_fouls_prop(
    player: PlayerForm,
    opponent: OpponentForm | None,
    setup: MatchSetup,
    line: float = 1.5,
) -> PropProbability:
    market = "player_fouls"
    if player.fouls_committed_per90 is None:
        return insufficient(
            market, player.name, "no fouls-committed-per-90 rate available",
            line=line, sample_matches=player.matches, sample_minutes=player.minutes,
        )
    mf = minutes_factor(setup.expected_minutes, confirmed=setup.minutes_confirmed)
    if not mf.applied:
        return insufficient(
            market, player.name, "no expected minutes — cannot scale the rate",
            line=line, sample_matches=player.matches, sample_minutes=player.minutes,
        )
    # Opponent's tendency to draw fouls (fouls_against = fouls the opponent draws).
    of = opponent_factor(
        opponent.fouls_against_per90 if opponent else None,
        setup.baselines.fouls_against,
        label="opp fouls drawn",
    )
    vf = venue_factor(setup.neutral, setup.is_home)
    lam = player.fouls_committed_per90 * mf.value * of.value * vf.value
    prob = poisson_over(line, lam)
    out = PropProbability(
        market=market,
        selection=player.name,
        line=line,
        probability=round(prob, 4),
        expected=round(lam, 3),
        base_rate=player.fouls_committed_per90,
        factors=[mf, of, vf],
        sample_matches=player.matches,
        sample_minutes=player.minutes,
        confidence=derive_confidence(
            player.matches, player.minutes, [mf, of, vf], stale=player.stale
        ),
    )
    out.add_note("baseline solo rate — duel elevation applied in the matchup engine (Phase 3)")
    note_unapplied(out)
    return out


def player_card_prop(
    player: PlayerForm,
    setup: MatchSetup,
    *,
    referee_cards_per_game: float | None = None,
    referee_baseline: float | None = None,
) -> PropProbability:
    """P(player shown a card). lambda from yellows/90 × minutes × referee factor."""
    market = "player_card"
    if player.yellow_per90 is None:
        return insufficient(
            market, player.name, "no cards-per-90 rate available",
            sample_matches=player.matches, sample_minutes=player.minutes,
        )
    mf = minutes_factor(setup.expected_minutes, confirmed=setup.minutes_confirmed)
    if not mf.applied:
        return insufficient(
            market, player.name, "no expected minutes — cannot scale the rate",
            sample_matches=player.matches, sample_minutes=player.minutes,
        )
    rf = _referee_factor(referee_cards_per_game, referee_baseline)
    lam = player.yellow_per90 * mf.value * rf.value
    prob = poisson_at_least_one(lam)
    out = PropProbability(
        market=market,
        selection=player.name,
        probability=round(prob, 4),
        expected=round(lam, 3),
        base_rate=player.yellow_per90,
        factors=[mf, rf],
        sample_matches=player.matches,
        sample_minutes=player.minutes,
        confidence=derive_confidence(
            player.matches, player.minutes, [mf, rf], stale=player.stale
        ),
    )
    out.add_note("baseline solo rate — duel elevation applied in the matchup engine (Phase 3)")
    note_unapplied(out)
    return out
