"""Wire the matchup engine to stored player rates.

Builds positional duels from two starting XIs, resolves each player's (shrunk)
per-90 rates from the DB, and computes the duel-elevated foul/card expectations.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import PlayerRate
from app.models.context import MatchSetup, PlayerForm
from app.models.factors import compute_baselines
from app.models.matchup import DuelResult, build_duels, model_duel
from app.models.shrinkage import apply_shrinkage, compute_player_baselines
from app.services.freshness import freshness_for
from app.services.props_service import _player_form, _resolve_player, _team_rates

_COMPLETE_SOURCES = {"statsbomb"}


def _form_for(
    session: Session, name: str, source: str, competition: str, season: str,
    player_baselines, complete: bool,
) -> PlayerForm | None:
    from app.ingestion.util import name_key

    pr = _resolve_player(session, name_key(name), source, competition, season)
    if pr is None:
        return None
    form = _player_form(pr)
    return apply_shrinkage(form, player_baselines, complete=complete)


def build_match_duels(
    session: Session,
    *,
    home_team: str,
    away_team: str,
    home_lineup: list[tuple[str, str]],
    away_lineup: list[tuple[str, str]],
    source: str,
    competition: str,
    season: str,
    expected_minutes: float = 90.0,
) -> list[DuelResult]:
    """Return duel-elevated foul/card results for a fixture's two lineups."""
    duels = build_duels(home_lineup, away_lineup, home_team=home_team, away_team=away_team)

    all_player_rates = list(
        session.execute(
            select(PlayerRate).where(
                PlayerRate.source == source,
                PlayerRate.competition == competition,
                PlayerRate.season == season,
            )
        ).scalars()
    )
    complete = source in _COMPLETE_SOURCES
    player_baselines = compute_player_baselines(all_player_rates, complete=complete)
    team_baselines = compute_baselines(_team_rates(session, source, competition, season))
    setup = MatchSetup(
        baselines=team_baselines,
        expected_minutes=expected_minutes,
        minutes_confirmed=False,
        neutral=True,
    )

    results: list[DuelResult] = []
    for duel in duels:
        defender = _form_for(session, duel.defender.name, source, competition, season,
                             player_baselines, complete)
        attacker = _form_for(session, duel.attacker.name, source, competition, season,
                            player_baselines, complete)
        if defender is None or attacker is None:
            continue
        results.append(model_duel(defender, attacker, player_baselines, setup, duel))

    # Sort by the most foul/card-elevated duels first — the bet-relevant ones.
    results.sort(
        key=lambda r: (r.duel_fouls_expected or 0.0),
        reverse=True,
    )
    return results
