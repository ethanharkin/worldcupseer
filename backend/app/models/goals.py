"""Goal-involvement prop models: anytime scorer, first scorer, assists.

Anytime: P(>=1 goal) = 1 - e^{-lambda}, lambda from the player's xG rate (or
realised goals where xG is absent), scaled by minutes, opponent defence, venue.

First scorer: P(player scores the match's first goal) ~
    (player_goal_lambda / match_total_goal_lambda) × (1 - e^{-match_total})
which correctly leaves probability mass on 0-0 (no first scorer).
"""

from __future__ import annotations

from app.models.base import PropProbability, derive_confidence, insufficient
from app.models.context import MatchSetup, OpponentForm, PlayerForm, note_unapplied
from app.models.distributions import poisson_at_least_one
from app.models.factors import Baselines, minutes_factor, opponent_factor, venue_factor


def expected_team_goals(
    team_attack_per90: float | None,
    opp_goals_against_per90: float | None,
    baseline_against: float | None,
) -> float | None:
    """A team's expected goals = its attack rate adjusted by opponent defence.

    Uses the team's goals/xG-for rate scaled by how the opponent's goals-conceded
    compares to the competition average. Returns None if the attack rate is missing.
    """
    if team_attack_per90 is None:
        return None
    factor = 1.0
    if opp_goals_against_per90 is not None and baseline_against and baseline_against > 0:
        factor = max(0.6, min(1.6, opp_goals_against_per90 / baseline_against))
    return team_attack_per90 * factor


def expected_match_total_goals(
    home_attack: float | None,
    home_opp_against: float | None,
    away_attack: float | None,
    away_opp_against: float | None,
    baselines: Baselines,
) -> float | None:
    """Sum of both teams' expected goals. Used for first-scorer + match goal lines."""
    mu = baselines.goals_mu or baselines.goals_against
    h = expected_team_goals(home_attack, home_opp_against, mu)
    a = expected_team_goals(away_attack, away_opp_against, mu)
    if h is None or a is None:
        return None
    return h + a


def _goal_lambda(
    player: PlayerForm, opponent: OpponentForm | None, setup: MatchSetup
) -> tuple[float | None, list, str | None]:
    """Expected goals (lambda) for the player, with the factor list + any note."""
    base = player.xg_per90
    note = None
    if base is None:
        base = player.goals_per90
        note = "no xG rate — using realised goals/90 (noisier)"
    if base is None:
        return None, [], "no xG or goals rate available"

    mf = minutes_factor(setup.expected_minutes, confirmed=setup.minutes_confirmed)
    if not mf.applied:
        return None, [mf], "no expected minutes — cannot scale the rate"
    # Opponent defence: prefer xG conceded, else goals conceded.
    if opponent and opponent.xg_against_per90 is not None:
        of = opponent_factor(
            opponent.xg_against_per90, setup.baselines.xg_against, label="xG conceded"
        )
    else:
        of = opponent_factor(
            opponent.goals_against_per90 if opponent else None,
            setup.baselines.goals_against,
            label="goals conceded",
        )
    vf = venue_factor(setup.neutral, setup.is_home)
    lam = base * mf.value * of.value * vf.value
    return lam, [mf, of, vf], note


def anytime_goalscorer(
    player: PlayerForm, opponent: OpponentForm | None, setup: MatchSetup
) -> PropProbability:
    market = "anytime_goalscorer"
    lam, factors, note = _goal_lambda(player, opponent, setup)
    if lam is None:
        return insufficient(
            market, player.name, note or "insufficient data",
            sample_matches=player.matches, sample_minutes=player.minutes,
        )
    prob = poisson_at_least_one(lam)
    out = PropProbability(
        market=market,
        selection=player.name,
        probability=round(prob, 4),
        expected=round(lam, 3),
        base_rate=player.xg_per90 if player.xg_per90 is not None else player.goals_per90,
        factors=factors,
        sample_matches=player.matches,
        sample_minutes=player.minutes,
        confidence=derive_confidence(
            player.matches, player.minutes, factors, stale=player.stale
        ),
    )
    if note:
        out.add_note(note)
    note_unapplied(out)
    return out


def first_goalscorer(
    player: PlayerForm,
    opponent: OpponentForm | None,
    setup: MatchSetup,
    match_total_goal_lambda: float | None,
) -> PropProbability:
    """First scorer. Requires the match's total expected goals (both teams)."""
    market = "first_goalscorer"
    lam, factors, note = _goal_lambda(player, opponent, setup)
    if lam is None:
        return insufficient(
            market, player.name, note or "insufficient data",
            sample_matches=player.matches, sample_minutes=player.minutes,
        )
    if match_total_goal_lambda is None or match_total_goal_lambda <= 0:
        return insufficient(
            market, player.name,
            "no match total-goals estimate — cannot derive first-scorer share",
            sample_matches=player.matches, sample_minutes=player.minutes,
        )
    share = min(1.0, lam / match_total_goal_lambda)
    any_goal = poisson_at_least_one(match_total_goal_lambda)
    prob = share * any_goal
    out = PropProbability(
        market=market,
        selection=player.name,
        probability=round(prob, 4),
        expected=round(lam, 3),
        base_rate=player.xg_per90 if player.xg_per90 is not None else player.goals_per90,
        factors=factors,
        sample_matches=player.matches,
        sample_minutes=player.minutes,
        confidence=derive_confidence(
            player.matches, player.minutes, factors, stale=player.stale
        ),
    )
    out.add_note(
        f"share of match goals {share:.1%} × P(any goal) {any_goal:.1%}"
    )
    if note:
        out.add_note(note)
    note_unapplied(out)
    return out


def anytime_assist(
    player: PlayerForm, opponent: OpponentForm | None, setup: MatchSetup
) -> PropProbability:
    """Anytime assist. xA-based where available; assists/90 otherwise (noisy)."""
    market = "anytime_assist"
    base = player.xa_per90
    note = None
    if base is None:
        base = player.assists_per90
        note = "no xA rate — using realised assists/90 (high variance, low trust)"
    if base is None:
        return insufficient(
            market, player.name, "no xA or assists rate available",
            sample_matches=player.matches, sample_minutes=player.minutes,
        )
    mf = minutes_factor(setup.expected_minutes, confirmed=setup.minutes_confirmed)
    if not mf.applied:
        return insufficient(
            market, player.name, "no expected minutes — cannot scale the rate",
            sample_matches=player.matches, sample_minutes=player.minutes,
        )
    of = opponent_factor(
        opponent.goals_against_per90 if opponent else None,
        setup.baselines.goals_against,
        label="goals conceded (assist proxy)",
    )
    vf = venue_factor(setup.neutral, setup.is_home)
    lam = base * mf.value * of.value * vf.value
    prob = poisson_at_least_one(lam)
    out = PropProbability(
        market=market,
        selection=player.name,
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
    if note:
        out.add_note(note)
    note_unapplied(out)
    return out
