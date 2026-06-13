"""Wire model probabilities to bookmaker odds → value assessments.

The core workflow: run the prop model for a player, take the Paddy Power price
(entered manually or ingested), de-vig against the complement when available, and
report edge / EV / a conservative fractional-Kelly stake.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.value import ValueAssessment, assess_value, devig_two_way
from app.services.props_service import player_props


def _find_prop(props: list, market: str, line: float | None):
    for p in props:
        if p.market != market:
            continue
        if line is None or (p.line is not None and abs(p.line - line) < 1e-9):
            return p
    return None


def _staking_kwargs() -> dict:
    s = get_settings()
    return {
        "kelly_multiplier": s.kelly_fraction,
        "bankroll": s.bankroll if s.bankroll > 0 else None,
        "max_stake": s.max_stake if s.max_stake > 0 else None,
    }


def assess_player_market(
    session: Session,
    *,
    player: str,
    market: str,
    over_odds: float,
    under_odds: float | None = None,
    line: float | None = None,
    opponent: str | None = None,
    source: str = "statsbomb",
    competition: str = "International - FIFA World Cup",
    season: str = "2022",
    expected_minutes: float = 90.0,
    bookmaker: str = "paddypower",
    explain: bool = False,
) -> ValueAssessment | None:
    """Assess one market for one player against a bookmaker price.

    `over_odds` is the price for the side the model prices (Over / Yes). Pass
    `under_odds` (the complement) to remove the vig; without it we compare against
    the raw implied probability and flag that.
    """
    from app.ingestion.util import name_key

    props = player_props(
        session,
        player_name_key=name_key(player),
        source=source,
        competition=competition,
        season=season,
        opponent_team_key=name_key(opponent) if opponent else None,
        expected_minutes=expected_minutes,
    )
    prop = _find_prop(props, market, line)
    if prop is None or prop.insufficient or prop.probability is None:
        return None

    fair = None
    overround = None
    if under_odds is not None:
        fair, _fair_under, overround = devig_two_way(over_odds, under_odds)

    assessment = assess_value(
        market=market,
        selection=prop.selection,
        model_probability=prop.probability,
        decimal_odds=over_odds,
        bookmaker=bookmaker,
        line=prop.line,
        fair_probability=fair,
        overround=overround,
        confidence=prop.confidence,
        **_staking_kwargs(),
    )

    if explain:
        from app.llm.summaries import summarize_value

        assessment.summary = summarize_value(session, assessment, prop)

    return assessment
