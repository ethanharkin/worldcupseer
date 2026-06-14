"""Wire model probabilities to bookmaker odds → value assessments.

The core workflow: run the prop model for a player, take the Paddy Power price
(entered manually or ingested), de-vig against the complement when available, and
report edge / EV / a conservative fractional-Kelly stake.
"""

from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Fixture, TeamElo, TeamRate
from app.models.distributions import poisson_over
from app.models.elo import anchor_goal_split
from app.models.factors import compute_baselines
from app.models.goals import expected_match_total_goals, expected_team_goals
from app.models.match import btts_yes_prob, match_outcome_probs
from app.models.value import ValueAssessment, assess_value, devig_two_way
from app.services.freshness import confidence_from_sample
from app.services.odds_service import devig_fixture
from app.services.props_service import player_props
from app.ingestion.team_aliases import canonical_team_key
from app.ingestion.util import name_key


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


# Source preference when a team has rates from several sources. Fresh, opponent-
# adjusted recent form wins (with enough sample); then current-season tournament
# stats; then StatsBomb history as a floor.
_SOURCE_RANK = {"api-football-form": 3, "api-football": 2, "statsbomb": 1}
_MIN_SAMPLE = 4


def _best_team_rate(
    session: Session, team_id: int | None, team_name: str | None
) -> TeamRate | None:
    """Best TeamRate (real goal rates) for a team, matched by API-Football id or
    canonical name, preferring the freshest source that has enough matches."""
    keys = {canonical_team_key(team_name), name_key(team_name)} - {None}
    conds = []
    if team_id is not None:
        conds.append(TeamRate.team_id == team_id)
    if keys:
        conds.append(TeamRate.name_key.in_(keys))
    if not conds:
        return None
    rows = session.execute(
        select(TeamRate).where(
            or_(*conds),
            TeamRate.goals_for_per90.is_not(None),
            TeamRate.goals_against_per90.is_not(None),
        )
    ).scalars().all()
    if not rows:
        return None

    def key(r: TeamRate) -> tuple:
        enough = (r.matches or 0) >= _MIN_SAMPLE
        rank = _SOURCE_RANK.get(r.source, 0) if enough else 0
        return (rank, r.matches or 0)

    return max(rows, key=key)


def _team_elo(session: Session, team_name: str | None) -> float | None:
    """Current World Football Elo for a team (cross-confederation anchor), matched
    by canonical name. None when we have no ingested rating — the caller then
    skips the anchor rather than guessing."""
    keys = {canonical_team_key(team_name), name_key(team_name)} - {None}
    if not keys:
        return None
    row = session.execute(
        select(TeamElo).where(TeamElo.name_key.in_(keys))
    ).scalars().first()
    return row.elo if row else None


def _anchored_lambdas(
    session: Session, fx: Fixture, home: TeamRate, away: TeamRate, mu: float | None
) -> tuple[float | None, float | None, str]:
    """Each team's expected goals (rate model), with the Elo anchor applied to the
    split where ratings exist. Returns (lam_home, lam_away, note) — the note is
    honest about whether the anchor was applied or skipped for missing data."""
    lam_home = expected_team_goals(home.goals_for_per90, away.goals_against_per90, mu)
    lam_away = expected_team_goals(away.goals_for_per90, home.goals_against_per90, mu)
    r_home = _team_elo(session, fx.home_team.name)
    r_away = _team_elo(session, fx.away_team.name)
    weight = get_settings().elo_anchor_weight
    lam_home, lam_away, applied = anchor_goal_split(
        lam_home, lam_away, r_home, r_away, weight=weight
    )
    if applied:
        note = (
            f"Elo anchor (weight {weight:.2f}): "
            f"{fx.home_team.name} {r_home:.0f} vs {fx.away_team.name} {r_away:.0f}"
        )
    else:
        missing = [
            t.name
            for t, r in ((fx.home_team, r_home), (fx.away_team, r_away))
            if r is None
        ]
        note = (
            "no Elo anchor — cross-confederation calibration not applied"
            + (f" (no rating for {', '.join(missing)})" if missing else "")
        )
    return lam_home, lam_away, note


def assess_fixture_markets(session: Session, fixture_id: int) -> list[ValueAssessment]:
    """Automatic edges on match-total-goals: model (from national-team rates) vs the
    de-vigged Paddy Power totals odds. Returns one assessment per priced O/U line.

    Honest about gaps: returns [] when team rates or totals odds are missing, rather
    than guessing. Corner/card markets need their own odds (per-event endpoint) and
    corner/foul rates, so they're not produced here yet.
    """
    fx = session.get(Fixture, fixture_id)
    if fx is None or fx.home_team is None or fx.away_team is None:
        return []

    home = _best_team_rate(session, fx.home_team_id, fx.home_team.name)
    away = _best_team_rate(session, fx.away_team_id, fx.away_team.name)
    if home is None or away is None:
        return []

    # Baselines from the chosen home rate's context (same source/comp/season set).
    context_rates = session.execute(
        select(TeamRate).where(
            TeamRate.source == home.source,
            TeamRate.competition == home.competition,
            TeamRate.season == home.season,
        )
    ).scalars().all()
    baselines = compute_baselines(context_rates)

    lam_total = expected_match_total_goals(
        home.goals_for_per90, away.goals_against_per90,
        away.goals_for_per90, home.goals_against_per90, baselines,
    )
    if lam_total is None or lam_total <= 0:
        return []

    sample = min(home.matches or 0, away.matches or 0)
    confidence = confidence_from_sample(sample, None)
    rate_note = (
        f"team goal rates: {home.source} {home.competition} {home.season} "
        f"(min {sample} matches)"
    )

    # Match-outcome (1X2) probabilities — the h2h market is what's priced.
    _mu = baselines.goals_mu or baselines.goals_against
    lam_home, lam_away, elo_note = _anchored_lambdas(session, fx, home, away, _mu)
    p_home, p_draw, p_away = match_outcome_probs(lam_home or 0.0, lam_away or 0.0)
    home_nk = name_key(fx.home_team.name)
    away_nk = name_key(fx.away_team.name)

    results: list[ValueAssessment] = []
    for market in devig_fixture(session, fixture_id):
        if market.market == "h2h":
            for o in market.outcomes:
                onk = name_key(o.selection)
                if onk == home_nk:
                    model_p = p_home
                elif onk == away_nk:
                    model_p = p_away
                elif o.selection.strip().lower() == "draw":
                    model_p = p_draw
                else:
                    continue
                a = assess_value(
                    market="match_result", selection=o.selection,
                    model_probability=model_p, decimal_odds=o.price_decimal,
                    fair_probability=o.fair if market.devigged else None,
                    overround=market.overround, confidence=confidence,
                    **_staking_kwargs(),
                )
                a.notes.append(rate_note)
                a.notes.append(
                    f"expected goals {fx.home_team.name} {lam_home:.2f} - "
                    f"{lam_away:.2f} {fx.away_team.name}"
                )
                a.notes.append(elo_note)
                results.append(a)
            continue
        if market.market == "btts":
            yes_p = btts_yes_prob(lam_home or 0.0, lam_away or 0.0)
            for o in market.outcomes:
                sel = o.selection.strip().lower()
                if sel == "yes":
                    model_p = yes_p
                elif sel == "no":
                    model_p = 1.0 - yes_p
                else:
                    continue
                a = assess_value(
                    market="btts", selection=o.selection,
                    model_probability=model_p, decimal_odds=o.price_decimal,
                    fair_probability=o.fair if market.devigged else None,
                    overround=market.overround, confidence=confidence,
                    **_staking_kwargs(),
                )
                a.notes.append(rate_note)
                a.notes.append(elo_note)
                results.append(a)
            continue
        if market.market != "totals" or market.line is None:
            continue
        over = next((o for o in market.outcomes if o.selection.lower() == "over"), None)
        under = next((o for o in market.outcomes if o.selection.lower() == "under"), None)
        if over is None:
            continue
        model_over = poisson_over(market.line, lam_total)
        a = assess_value(
            market="match_total_goals",
            selection=f"Over {market.line}",
            model_probability=model_over,
            decimal_odds=over.price_decimal,
            line=market.line,
            fair_probability=over.fair if market.devigged else None,
            overround=market.overround,
            confidence=confidence,
            **_staking_kwargs(),
        )
        a.notes.append(rate_note)
        a.notes.append(f"match expected total goals (Poisson mean) {lam_total:.2f}")
        results.append(a)
        if under is not None:
            au = assess_value(
                market="match_total_goals",
                selection=f"Under {market.line}",
                model_probability=1.0 - model_over,
                decimal_odds=under.price_decimal,
                line=market.line,
                fair_probability=under.fair if market.devigged else None,
                overround=market.overround,
                confidence=confidence,
                **_staking_kwargs(),
            )
            au.notes.append(rate_note)
            results.append(au)

    results.sort(key=lambda a: a.edge, reverse=True)
    return results


def explain_fixture_market(
    session: Session,
    fixture_id: int,
    *,
    market: str,
    selection: str,
    line: float | None = None,
) -> ValueAssessment | None:
    """Generate (and cache) an LLM write-up for one match-market edge, on demand.

    Recomputes the exact same assessment shown in the value bar — so the prose is
    grounded in the same numbers — then attaches the Claude summary. Returns the
    assessment with `.summary` populated, or None if the market isn't found.
    `summary` stays None (numbers still returned) if the LLM is unavailable.
    """
    from app.llm.summaries import summarize_value

    sel_nk = name_key(selection)
    for a in assess_fixture_markets(session, fixture_id):
        if a.market != market:
            continue
        if name_key(a.selection) != sel_nk:
            continue
        if line is not None and not (a.line is not None and abs(a.line - line) < 1e-9):
            continue
        a.summary = summarize_value(session, a, None)
        return a
    return None


def assess_fixture_player_market(
    session: Session,
    fixture_id: int,
    *,
    player: str,
    side: str,
    market: str,
    over_odds: float,
    under_odds: float | None = None,
    line: float | None = None,
    explain: bool = False,
) -> ValueAssessment | None:
    """Value for one player-prop row on the fixture player board vs a Paddy Power
    price entered inline.

    Resolves the player rate, opponent form and expected minutes the SAME way the
    player board does (`best_player_rate` + merged opponent + national minutes), so
    the model probability here is identical to the one shown on the row — never a
    second, divergent figure. Returns None (insufficient) rather than guessing when
    the rate/market isn't there.
    """
    from app.services.props_service import (
        _merged_opponent_form,
        best_player_rate,
        expected_national_minutes,
    )

    fx = session.get(Fixture, fixture_id)
    if fx is None or fx.home_team is None or fx.away_team is None:
        return None
    if side == "home":
        opp = fx.away_team
    elif side == "away":
        opp = fx.home_team
    else:
        return None

    nk = name_key(player)
    pr = best_player_rate(session, nk)
    if pr is None:
        return None
    opp_form = _merged_opponent_form(session, opp.id, opp.name)
    em, _ = expected_national_minutes(session, nk, default=90.0)
    props = player_props(
        session, player_rate=pr, opponent_form=opp_form, expected_minutes=em,
    )
    prop = _find_prop(props, market, line)
    if prop is None or prop.insufficient or prop.probability is None:
        return None

    fair = overround = None
    if under_odds is not None:
        fair, _fair_under, overround = devig_two_way(over_odds, under_odds)

    a = assess_value(
        market=market, selection=prop.selection, model_probability=prop.probability,
        decimal_odds=over_odds, bookmaker="paddypower", line=prop.line,
        fair_probability=fair, overround=overround, confidence=prop.confidence,
        **_staking_kwargs(),
    )
    if explain:
        from app.llm.summaries import summarize_value

        a.summary = summarize_value(session, a, prop)
    return a


def fixture_model_board(session: Session, fixture_id: int) -> dict | None:
    """Model probabilities for the main match markets (1X2, total goals O/U, BTTS),
    from the form-based goal model, with fair decimal odds for manual comparison.

    Surfaces the model's numbers even where the bookmaker market isn't ingested, so
    you can shop a Paddy Power price against them. Returns None when team rates are
    missing (no guessing)."""
    fx = session.get(Fixture, fixture_id)
    if fx is None or fx.home_team is None or fx.away_team is None:
        return None
    home = _best_team_rate(session, fx.home_team_id, fx.home_team.name)
    away = _best_team_rate(session, fx.away_team_id, fx.away_team.name)
    if home is None or away is None:
        return None

    context_rates = session.execute(
        select(TeamRate).where(
            TeamRate.source == home.source,
            TeamRate.competition == home.competition,
            TeamRate.season == home.season,
        )
    ).scalars().all()
    baselines = compute_baselines(context_rates)
    _mu = baselines.goals_mu or baselines.goals_against
    lam_home, lam_away, elo_note = _anchored_lambdas(session, fx, home, away, _mu)
    if lam_home is None or lam_away is None:
        return None
    lam_total = lam_home + lam_away

    p_home, p_draw, p_away = match_outcome_probs(lam_home, lam_away)
    rows: list[dict] = [
        {"market": "match_result", "selection": fx.home_team.name, "probability": p_home},
        {"market": "match_result", "selection": "Draw", "probability": p_draw},
        {"market": "match_result", "selection": fx.away_team.name, "probability": p_away},
    ]
    for line in (1.5, 2.5, 3.5):
        over = poisson_over(line, lam_total)
        rows.append({"market": "total_goals", "selection": f"Over {line}", "probability": over})
        rows.append({"market": "total_goals", "selection": f"Under {line}", "probability": 1.0 - over})
    btts = btts_yes_prob(lam_home, lam_away)
    rows.append({"market": "btts", "selection": "Yes", "probability": btts})
    rows.append({"market": "btts", "selection": "No", "probability": 1.0 - btts})

    for r in rows:
        p = r["probability"]
        r["probability"] = round(p, 4)
        r["fair_odds"] = round(1.0 / p, 2) if p and p > 0 else None

    sample = min(home.matches or 0, away.matches or 0)
    return {
        "home_team": fx.home_team.name,
        "away_team": fx.away_team.name,
        "home_xg": round(lam_home, 2),
        "away_xg": round(lam_away, 2),
        "home_elo": _team_elo(session, fx.home_team.name),
        "away_elo": _team_elo(session, fx.away_team.name),
        "confidence": confidence_from_sample(sample, None),
        "note": f"{home.source} {home.competition} {home.season} (min {sample} matches)",
        "elo_note": elo_note,
        "rows": rows,
    }
