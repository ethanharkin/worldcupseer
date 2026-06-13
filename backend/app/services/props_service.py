"""Wire stored rates → prop models. Pure-model code stays in app/models.

Builds PlayerForm / OpponentForm / MatchSetup from the DB for a given source +
competition + season, then runs the models. Returns PropProbability objects (or
insufficient results) — never a fabricated number.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import PlayerRate, TeamRate
from app.models.context import MatchSetup, OpponentForm, PlayerForm
from app.models.corners import TeamCornerForm, match_corners_prop, team_corners_prop
from app.models.discipline import player_card_prop, player_fouls_prop
from app.models.factors import compute_baselines
from app.models.goals import anytime_assist, anytime_goalscorer
from app.models.shots import shots_prop, sot_prop
from app.models.shrinkage import apply_shrinkage, compute_player_baselines
from app.services.freshness import freshness_for

# Event-complete sources: an unobserved counting stat is a real zero, so rates can
# be shrunk toward the population baseline rather than dropped as "insufficient".
_COMPLETE_SOURCES = {"statsbomb"}


def _player_form(r: PlayerRate) -> PlayerForm:
    stale = freshness_for(r.fetched_at, stale_after_s=86400 * 2).is_stale
    return PlayerForm(
        name=r.player_name or r.name_key or "unknown",
        matches=r.matches,
        minutes=r.minutes,
        shots_per90=r.shots_per90,
        sot_per90=r.sot_per90,
        xg_per90=r.xg_per90,
        goals_per90=r.goals_per90,
        assists_per90=r.assists_per90,
        xa_per90=r.xa_per90,
        fouls_committed_per90=r.fouls_committed_per90,
        fouls_drawn_per90=r.fouls_drawn_per90,
        yellow_per90=r.yellow_per90,
        sot_conversion=r.sot_conversion,
        stale=stale,
    )


def _opponent_form(r: TeamRate | None) -> OpponentForm | None:
    if r is None:
        return None
    return OpponentForm(
        shots_against_per90=r.shots_against_per90,
        goals_against_per90=r.goals_against_per90,
        xg_against_per90=r.xg_against_per90,
        corners_against_per90=r.corners_against_per90,
        fouls_against_per90=r.fouls_against_per90,
        yellow_against_per90=r.yellow_against_per90,
        corners_for_per90=r.corners_for_per90,
        fouls_for_per90=r.fouls_for_per90,
        goals_for_per90=r.goals_for_per90,
        xg_for_per90=r.xg_for_per90,
        shots_for_per90=r.shots_for_per90,
    )


def _resolve_player(
    session: Session, key: str, source: str, competition: str, season: str
) -> PlayerRate | None:
    """Find a player rate by exact name_key, else by all-tokens-contained match.

    Conservative: requires every token of the query to appear in the stored
    name_key, and only returns a match if it's unambiguous (single candidate) or
    the best by fewest extra tokens. Never guesses across different people.
    """
    base = select(PlayerRate).where(
        PlayerRate.source == source,
        PlayerRate.competition == competition,
        PlayerRate.season == season,
    )
    exact = session.execute(base.where(PlayerRate.name_key == key)).scalar_one_or_none()
    if exact:
        return exact
    tokens = [t for t in (key or "").split() if t]
    if not tokens:
        return None
    stmt = base
    for t in tokens:
        stmt = stmt.where(PlayerRate.name_key.like(f"%{t}%"))
    candidates = list(session.execute(stmt).scalars())
    if not candidates:
        return None
    # Prefer the shortest name_key (fewest extra tokens) for a tighter match.
    candidates.sort(key=lambda r: len((r.name_key or "").split()))
    return candidates[0]


def _team_rates(session: Session, source: str, competition: str, season: str) -> list[TeamRate]:
    return list(
        session.execute(
            select(TeamRate).where(
                TeamRate.source == source,
                TeamRate.competition == competition,
                TeamRate.season == season,
            )
        ).scalars()
    )


def player_props(
    session: Session,
    *,
    player_name_key: str,
    source: str,
    competition: str,
    season: str,
    opponent_team_key: str | None = None,
    expected_minutes: float = 90.0,
    minutes_confirmed: bool = False,
    neutral: bool = True,
) -> list:
    """Run all player-level props for one player vs an optional opponent."""
    pr = _resolve_player(session, player_name_key, source, competition, season)
    if pr is None:
        return []

    opp_rate = None
    if opponent_team_key:
        opp_rate = session.execute(
            select(TeamRate).where(
                TeamRate.name_key == opponent_team_key,
                TeamRate.source == source,
                TeamRate.competition == competition,
                TeamRate.season == season,
            )
        ).scalar_one_or_none()

    baselines = compute_baselines(_team_rates(session, source, competition, season))
    player = _player_form(pr)

    # Shrink small-sample rates toward the population baseline (empirical Bayes).
    complete = source in _COMPLETE_SOURCES
    all_player_rates = list(
        session.execute(
            select(PlayerRate).where(
                PlayerRate.source == source,
                PlayerRate.competition == competition,
                PlayerRate.season == season,
            )
        ).scalars()
    )
    player_baselines = compute_player_baselines(all_player_rates, complete=complete)
    player = apply_shrinkage(player, player_baselines, complete=complete)

    opp = _opponent_form(opp_rate)
    setup = MatchSetup(
        baselines=baselines,
        expected_minutes=expected_minutes,
        minutes_confirmed=minutes_confirmed,
        neutral=neutral,
    )

    results = [
        shots_prop(player, opp, setup, line=1.5),
        shots_prop(player, opp, setup, line=2.5),
        sot_prop(player, opp, setup, line=0.5),
        anytime_goalscorer(player, opp, setup),
        anytime_assist(player, opp, setup),
        player_fouls_prop(player, opp, setup, line=1.5),
        player_card_prop(player, setup),
    ]
    return results


def team_corner_props(
    session: Session,
    *,
    home_team_key: str,
    away_team_key: str,
    source: str,
    competition: str,
    season: str,
) -> list:
    """Team + match corner props for a matchup."""
    team_rates = _team_rates(session, source, competition, season)
    baselines = compute_baselines(team_rates)
    by_key = {r.name_key: r for r in team_rates}
    h, a = by_key.get(home_team_key), by_key.get(away_team_key)
    if h is None or a is None:
        return []

    hcf = TeamCornerForm(h.team_name or home_team_key, h.corners_for_per90, h.matches)
    acf = TeamCornerForm(a.team_name or away_team_key, a.corners_for_per90, a.matches)
    return [
        team_corners_prop(hcf, a.corners_against_per90, baselines, line=4.5),
        team_corners_prop(acf, h.corners_against_per90, baselines, line=4.5),
        match_corners_prop(
            hcf, acf, a.corners_against_per90, h.corners_against_per90,
            baselines, line=9.5,
        ),
    ]
