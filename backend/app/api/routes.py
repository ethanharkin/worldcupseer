"""REST endpoints exposing fixtures, lineups, rates, odds — all with freshness.

Phase 1 surface. Modelling/value/LLM endpoints arrive in later phases. Every
data row is returned with a freshness stamp; rate rows also carry a confidence
band so the frontend never shows a bare number without context.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import __version__
from app.config import get_settings
from app.db.database import get_session
from app.db.models import (
    Fixture,
    IngestionLog,
    LineupEntry,
    OddsSnapshot,
    PlayerRate,
    Team,
)
from app.api import schemas as sc
from app.ingestion.budget import used_today
from app.ingestion.odds_api import record_manual_odds
from app.services.freshness import confidence_from_sample, freshness_for

router = APIRouter()


def _fresh(dt) -> sc.FreshnessOut:
    f = freshness_for(dt)
    return sc.FreshnessOut(
        fetched_at=f.fetched_at, age_seconds=f.age_seconds,
        label=f.label, is_stale=f.is_stale,
    )


def _team_out(team: Team | None) -> sc.TeamOut | None:
    if team is None:
        return None
    return sc.TeamOut(
        id=team.id, name=team.name, country=team.country, logo_url=team.logo_url
    )


# ─────────────────────────────────────────────────────────────────────────────


@router.get("/status", response_model=sc.StatusOut)
def status(session: Session = Depends(get_session)) -> sc.StatusOut:
    settings = get_settings()

    def last_log(source: str):
        return session.execute(
            select(IngestionLog)
            .where(IngestionLog.source == source)
            .order_by(IngestionLog.started_at.desc())
            .limit(1)
        ).scalar_one_or_none()

    sources: list[sc.SourceHealthOut] = []
    spec = [
        ("api-football", Fixture, settings.api_football_daily_budget, settings.has_api_football),
        ("odds-api", OddsSnapshot, settings.odds_api_daily_budget, settings.has_odds_api),
        ("fbref", PlayerRate, None, True),
        ("statsbomb", PlayerRate, None, True),
    ]
    for name, model, budget, has_key in spec:
        lg = last_log(name)
        if model is PlayerRate:
            rows = session.execute(
                select(func.count()).select_from(PlayerRate).where(PlayerRate.source == name)
            ).scalar_one()
        else:
            rows = session.execute(select(func.count()).select_from(model)).scalar_one()
        sources.append(
            sc.SourceHealthOut(
                source=name,
                last_run=lg.started_at if lg else None,
                last_status=lg.status if lg else None,
                rows_total=int(rows),
                requests_today=used_today(session, name),
                daily_budget=budget,
                key_configured=has_key,
            )
        )

    return sc.StatusOut(
        app="worldcupseer",
        version=__version__,
        database=settings.database_url,
        sources=sources,
    )


@router.get("/fixtures", response_model=list[sc.FixtureOut])
def list_fixtures(
    session: Session = Depends(get_session),
    upcoming_only: bool = Query(False, description="Only fixtures not yet finished"),
    limit: int = Query(200, ge=1, le=500),
) -> list[sc.FixtureOut]:
    stmt = select(Fixture).order_by(Fixture.kickoff_utc.asc().nulls_last()).limit(limit)
    if upcoming_only:
        stmt = (
            select(Fixture)
            .where(Fixture.status_short.notin_(["FT", "AET", "PEN"]))
            .order_by(Fixture.kickoff_utc.asc().nulls_last())
            .limit(limit)
        )
    fixtures = session.execute(stmt).scalars().all()
    return [
        sc.FixtureOut(
            id=fx.id,
            round=fx.round,
            stage=fx.stage,
            kickoff_utc=fx.kickoff_utc,
            status_short=fx.status_short,
            venue_name=fx.venue_name,
            venue_city=fx.venue_city,
            neutral_venue=fx.neutral_venue,
            referee=fx.referee,
            home_team=_team_out(fx.home_team),
            away_team=_team_out(fx.away_team),
            home_goals=fx.home_goals,
            away_goals=fx.away_goals,
            freshness=_fresh(fx.fetched_at),
        )
        for fx in fixtures
    ]


@router.get("/fixtures/{fixture_id}/lineups", response_model=sc.FixtureLineupsOut)
def fixture_lineups(
    fixture_id: int, session: Session = Depends(get_session)
) -> sc.FixtureLineupsOut:
    fixture = session.get(Fixture, fixture_id)
    if fixture is None:
        raise HTTPException(404, "fixture not found")

    entries = (
        session.execute(
            select(LineupEntry).where(LineupEntry.fixture_id == fixture_id)
        )
        .scalars()
        .all()
    )

    def build(team_id: int | None) -> sc.LineupTeamOut | None:
        if team_id is None:
            return None
        team_entries = [e for e in entries if e.team_id == team_id]
        if not team_entries:
            return None
        players = [
            sc.LineupPlayerOut(
                player_id=e.player_id,
                player_name=e.player_name,
                is_starter=e.is_starter,
                position=e.position,
                grid=e.grid,
                shirt_number=e.shirt_number,
            )
            for e in team_entries
        ]
        return sc.LineupTeamOut(
            team=_team_out(session.get(Team, team_id)),
            formation=next((e.formation for e in team_entries if e.formation), None),
            is_confirmed=any(e.is_confirmed for e in team_entries),
            players=players,
        )

    latest = max((e.fetched_at for e in entries), default=fixture.fetched_at)
    return sc.FixtureLineupsOut(
        fixture_id=fixture_id,
        home=build(fixture.home_team_id),
        away=build(fixture.away_team_id),
        freshness=_fresh(latest),
    )


@router.get("/players/{player_id}/rates", response_model=list[sc.PlayerRateOut])
def player_rates(
    player_id: int, session: Session = Depends(get_session)
) -> list[sc.PlayerRateOut]:
    rates = (
        session.execute(select(PlayerRate).where(PlayerRate.player_id == player_id))
        .scalars()
        .all()
    )
    return [_rate_out(r) for r in rates]


@router.get("/rates/search", response_model=list[sc.PlayerRateOut])
def search_rates(
    q: str = Query(..., min_length=2, description="Player name fragment"),
    session: Session = Depends(get_session),
    limit: int = Query(50, ge=1, le=200),
) -> list[sc.PlayerRateOut]:
    like = f"%{q.lower()}%"
    rates = (
        session.execute(
            select(PlayerRate)
            .where(func.lower(PlayerRate.player_name).like(like))
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return [_rate_out(r) for r in rates]


def _rate_out(r: PlayerRate) -> sc.PlayerRateOut:
    f = freshness_for(r.fetched_at, stale_after_s=86400 * 2)
    conf = confidence_from_sample(r.matches, r.minutes, stale=f.is_stale)
    return sc.PlayerRateOut(
        player_name=r.player_name,
        team_name=r.team_name,
        source=r.source,
        competition=r.competition,
        season=r.season,
        matches=r.matches,
        minutes=r.minutes,
        goals_per90=r.goals_per90,
        assists_per90=r.assists_per90,
        xg_per90=r.xg_per90,
        xa_per90=r.xa_per90,
        shots_per90=r.shots_per90,
        sot_per90=r.sot_per90,
        key_passes_per90=r.key_passes_per90,
        fouls_committed_per90=r.fouls_committed_per90,
        fouls_drawn_per90=r.fouls_drawn_per90,
        yellow_per90=r.yellow_per90,
        red_per90=r.red_per90,
        sot_conversion=r.sot_conversion,
        confidence=conf,
        freshness=sc.FreshnessOut(
            fetched_at=f.fetched_at, age_seconds=f.age_seconds,
            label=f.label, is_stale=f.is_stale,
        ),
    )


@router.get("/fixtures/{fixture_id}/odds", response_model=list[sc.OddsOut])
def fixture_odds(
    fixture_id: int, session: Session = Depends(get_session)
) -> list[sc.OddsOut]:
    snaps = (
        session.execute(
            select(OddsSnapshot)
            .where(OddsSnapshot.fixture_id == fixture_id)
            .order_by(OddsSnapshot.fetched_at.desc())
        )
        .scalars()
        .all()
    )
    return [
        sc.OddsOut(
            id=s.id, fixture_id=s.fixture_id, bookmaker=s.bookmaker, market=s.market,
            selection=s.selection, line=s.line, price_decimal=s.price_decimal,
            is_manual=s.is_manual, freshness=_fresh(s.fetched_at),
        )
        for s in snaps
    ]


@router.get("/fixtures/{fixture_id}/odds/devigged", response_model=list[sc.DeviggedMarketOut])
def fixture_odds_devigged(
    fixture_id: int, session: Session = Depends(get_session)
) -> list[sc.DeviggedMarketOut]:
    """Bookmaker odds for a fixture, de-vigged into fair probabilities per market."""
    from app.services.odds_service import devig_fixture

    markets = devig_fixture(session, fixture_id)
    return [
        sc.DeviggedMarketOut(
            bookmaker=m.bookmaker, market=m.market, line=m.line,
            devigged=m.devigged, overround=m.overround, is_manual=m.is_manual,
            outcomes=[
                sc.DeviggedOutcomeOut(
                    selection=o.selection, price_decimal=o.price_decimal,
                    implied=o.implied, fair=o.fair,
                )
                for o in m.outcomes
            ],
        )
        for m in markets
    ]


@router.post("/odds/manual", response_model=sc.OddsOut)
def add_manual_odds(
    payload: sc.ManualOddsIn, session: Session = Depends(get_session)
) -> sc.OddsOut:
    """Record a hand-entered Paddy Power price (for props the API doesn't carry)."""
    new_id = record_manual_odds(
        session,
        fixture_id=payload.fixture_id,
        market=payload.market,
        selection=payload.selection,
        price_decimal=payload.price_decimal,
        line=payload.line,
        bookmaker=payload.bookmaker,
    )
    s = session.get(OddsSnapshot, new_id)
    return sc.OddsOut(
        id=s.id, fixture_id=s.fixture_id, bookmaker=s.bookmaker, market=s.market,
        selection=s.selection, line=s.line, price_decimal=s.price_decimal,
        is_manual=s.is_manual, freshness=_fresh(s.fetched_at),
    )


def _prop_out(p) -> sc.PropOut:
    return sc.PropOut(
        market=p.market,
        selection=p.selection,
        line=p.line,
        probability=p.probability,
        expected=p.expected,
        base_rate=p.base_rate,
        confidence=p.confidence,
        sample_matches=p.sample_matches,
        sample_minutes=p.sample_minutes,
        insufficient=p.insufficient,
        factors=[
            sc.AdjustmentFactorOut(name=f.name, value=f.value, applied=f.applied, basis=f.basis)
            for f in p.factors
        ],
        notes=p.notes,
    )


@router.get("/props/player", response_model=list[sc.PropOut])
def player_prop_board(
    player: str = Query(..., min_length=2),
    opponent: str | None = Query(None),
    source: str = Query("statsbomb"),
    competition: str = Query("International - FIFA World Cup"),
    season: str = Query("2022"),
    minutes: float = Query(90.0, ge=1, le=120),
    session: Session = Depends(get_session),
) -> list[sc.PropOut]:
    """Run the prop models for one player. Every number traces to ingested rates."""
    from app.ingestion.util import name_key
    from app.services.props_service import player_props

    results = player_props(
        session,
        player_name_key=name_key(player),
        source=source,
        competition=competition,
        season=season,
        opponent_team_key=name_key(opponent) if opponent else None,
        expected_minutes=minutes,
    )
    return [_prop_out(r) for r in results]


@router.get("/value/player", response_model=sc.ValueOut)
def player_value(
    player: str = Query(..., min_length=2),
    market: str = Query(...),
    over_odds: float = Query(..., gt=1.0),
    under_odds: float | None = Query(None, gt=1.0),
    line: float | None = Query(None),
    opponent: str | None = Query(None),
    minutes: float = Query(90.0, ge=1, le=120),
    explain: bool = Query(False, description="Add an LLM write-up if a key is set"),
    source: str = Query("statsbomb"),
    competition: str = Query("International - FIFA World Cup"),
    season: str = Query("2022"),
    session: Session = Depends(get_session),
) -> sc.ValueOut:
    """Model probability vs a (de-vigged) bookmaker price → edge / EV / Kelly."""
    from app.services.value_service import assess_player_market

    a = assess_player_market(
        session, player=player, market=market, over_odds=over_odds,
        under_odds=under_odds, line=line, opponent=opponent, source=source,
        competition=competition, season=season, expected_minutes=minutes,
        explain=explain,
    )
    if a is None:
        raise HTTPException(404, "no model probability for that player/market (insufficient data?)")
    return sc.ValueOut(**a.__dict__)


@router.get("/statsbomb/matches", response_model=list[sc.StatsbombMatchOut])
def statsbomb_matches(
    competition_id: int = Query(43),
    season_id: int = Query(106),
) -> list[sc.StatsbombMatchOut]:
    """List StatsBomb World Cup matches for the fixtures rail (demo data, no key)."""
    from app.ingestion import statsbomb_source

    return [
        sc.StatsbombMatchOut(match_id=m["match_id"], home=m["home"],
                             away=m["away"], stage=m["stage"])
        for m in statsbomb_source.list_match_fixtures(competition_id, season_id)
    ]


@router.get("/fixtures/{fixture_id}/value-markets", response_model=list[sc.ValueOut])
def fixture_value_markets(
    fixture_id: int, session: Session = Depends(get_session)
) -> list[sc.ValueOut]:
    """Automatic match-market edges: model (national-team rates) vs de-vigged odds."""
    from app.services.value_service import assess_fixture_markets

    return [sc.ValueOut(**a.__dict__) for a in assess_fixture_markets(session, fixture_id)]


@router.get("/fixtures/{fixture_id}/value-markets/explain", response_model=sc.ValueOut)
def fixture_market_explain(
    fixture_id: int,
    market: str = Query(..., description="e.g. match_result, btts, match_total_goals"),
    selection: str = Query(..., description="e.g. Ecuador, Yes, Over 2.5"),
    line: float | None = Query(None),
    session: Session = Depends(get_session),
) -> sc.ValueOut:
    """On-demand Claude write-up for one match-market edge. Same numbers as the bar;
    `summary` is null (numbers still returned) when no ANTHROPIC_API_KEY is set."""
    from app.services.value_service import explain_fixture_market

    a = explain_fixture_market(
        session, fixture_id, market=market, selection=selection, line=line
    )
    if a is None:
        raise HTTPException(404, "market/selection not found for that fixture")
    return sc.ValueOut(**a.__dict__)


@router.get("/fixtures/{fixture_id}/player-value", response_model=sc.ValueOut)
def fixture_player_value(
    fixture_id: int,
    player: str = Query(..., min_length=1, description="Player name as on the board"),
    side: str = Query(..., pattern="^(home|away)$", description="Which team the player is on"),
    market: str = Query(..., description="anytime_goalscorer | player_fouls | player_card"),
    over_odds: float = Query(..., gt=1.0, description="Paddy Power price for the modelled side"),
    under_odds: float | None = Query(None, gt=1.0, description="Complement, to de-vig"),
    line: float | None = Query(None),
    explain: bool = Query(False, description="Add a Claude write-up if a key is set"),
    session: Session = Depends(get_session),
) -> sc.ValueOut:
    """Inline value for one player-prop row vs a hand-entered Paddy Power price.

    Uses the same model probability shown on the player board (no second figure).
    404 when the player/market has insufficient data — never a guessed number."""
    from app.services.value_service import assess_fixture_player_market

    a = assess_fixture_player_market(
        session, fixture_id, player=player, side=side, market=market,
        over_odds=over_odds, under_odds=under_odds, line=line, explain=explain,
    )
    if a is None:
        raise HTTPException(404, "insufficient data for that player/market")
    return sc.ValueOut(**a.__dict__)


@router.post("/fixtures/{fixture_id}/player-odds", response_model=dict)
def save_player_odds(
    fixture_id: int, body: sc.PlayerOddsIn, session: Session = Depends(get_session)
) -> dict:
    """Persist a hand-entered Paddy Power player-prop price so the board shows its
    edge on reload (the feed doesn't carry props)."""
    from app.services.props_service import save_player_prop_price

    save_player_prop_price(
        session, fixture_id=fixture_id, player=body.player, market=body.market,
        line=body.line, over_odds=body.over_odds, under_odds=body.under_odds,
    )
    return {"saved": True}


@router.delete("/fixtures/{fixture_id}/player-odds", response_model=dict)
def clear_player_odds(
    fixture_id: int,
    player: str = Query(...),
    market: str = Query(...),
    line: float | None = Query(None),
    session: Session = Depends(get_session),
) -> dict:
    """Remove a saved player-prop price."""
    from app.services.props_service import clear_player_prop_price

    clear_player_prop_price(
        session, fixture_id=fixture_id, player=player, market=market, line=line
    )
    return {"cleared": True}


@router.get("/fixtures/{fixture_id}/player-board", response_model=sc.PlayerBoardOut | None)
def fixture_player_board(
    fixture_id: int, session: Session = Depends(get_session)
) -> sc.PlayerBoardOut | None:
    """Per-team player predictions for a fixture: who's likely to score / commit
    fouls / be carded, ranked and opponent-adjusted. Needs squads + player rates."""
    from app.services.props_service import fixture_player_props

    board = fixture_player_props(session, fixture_id)
    if board is None:
        return None
    return sc.PlayerBoardOut(**board)


@router.get("/fixtures/{fixture_id}/model-board", response_model=sc.ModelBoardOut | None)
def fixture_model_board_route(
    fixture_id: int, session: Session = Depends(get_session)
) -> sc.ModelBoardOut | None:
    """Model probabilities + fair odds for the main match markets (1X2, totals, BTTS)."""
    from app.services.value_service import fixture_model_board

    board = fixture_model_board(session, fixture_id)
    if board is None:
        return None
    return sc.ModelBoardOut(**board)


@router.get("/duels/statsbomb", response_model=list[sc.DuelOut])
def statsbomb_duels(
    match_id: int = Query(..., description="StatsBomb match id"),
    source: str = Query("statsbomb"),
    competition: str = Query("International - FIFA World Cup"),
    season: str = Query("2022"),
    session: Session = Depends(get_session),
) -> list[sc.DuelOut]:
    """Positional duels + foul/card elevation for a StatsBomb match (demo data)."""
    from app.ingestion import statsbomb_source
    from app.services.matchup_service import build_match_duels

    lineups = statsbomb_source.match_starting_positions(match_id)
    if len(lineups) != 2:
        raise HTTPException(404, "could not read two starting XIs for that match")
    (home_team, home_lineup), (away_team, away_lineup) = list(lineups.items())
    results = build_match_duels(
        session,
        home_team=home_team, away_team=away_team,
        home_lineup=home_lineup, away_lineup=away_lineup,
        source=source, competition=competition, season=season,
    )
    out = []
    for r in results:
        fp, cp = r.defender_fouls, r.defender_card
        out.append(
            sc.DuelOut(
                kind=r.duel.kind,
                defender_name=r.duel.defender.name,
                defender_team=r.duel.defender_team,
                defender_position=r.duel.defender.position,
                attacker_name=r.duel.attacker.name,
                attacker_team=r.duel.attacker_team,
                attacker_position=r.duel.attacker.position,
                defender_fouls_committed_per90=r.defender_fouls_committed_per90,
                attacker_fouls_drawn_per90=r.attacker_fouls_drawn_per90,
                solo_fouls_expected=r.solo_fouls_expected,
                duel_fouls_expected=r.duel_fouls_expected,
                elevation=r.elevation,
                foul_line=fp.line,
                foul_prob=fp.probability,
                card_prob=cp.probability,
                confidence=fp.confidence,
                insufficient=fp.insufficient,
                notes=fp.notes,
            )
        )
    return out


@router.get("/ingestion/log", response_model=list[sc.IngestionLogOut])
def ingestion_log(
    session: Session = Depends(get_session),
    limit: int = Query(50, ge=1, le=200),
) -> list[sc.IngestionLogOut]:
    rows = (
        session.execute(
            select(IngestionLog).order_by(IngestionLog.started_at.desc()).limit(limit)
        )
        .scalars()
        .all()
    )
    return [
        sc.IngestionLogOut(
            id=r.id, started_at=r.started_at, source=r.source, endpoint=r.endpoint,
            status=r.status, rows_written=r.rows_written,
            requests_used=r.requests_used, message=r.message,
        )
        for r in rows
    ]


# ── Bet ledger ───────────────────────────────────────────────────────────────


@router.post("/bets", response_model=sc.BetOut)
def create_bet(
    body: sc.BetCreate, session: Session = Depends(get_session)
) -> sc.BetOut:
    """Log a flagged/placed bet with the model's read at this moment."""
    from app.services.bets_service import record_bet

    bet = record_bet(session, body.model_dump())
    return sc.BetOut.model_validate(bet)


@router.get("/bets", response_model=sc.BetLogOut)
def list_bets_route(session: Session = Depends(get_session)) -> sc.BetLogOut:
    """The ledger + aggregate performance (ROI, hit-rate, calibration)."""
    from app.services.bets_service import list_bets, summary

    bets = list_bets(session)
    return sc.BetLogOut(
        bets=[sc.BetOut.model_validate(b) for b in bets],
        summary=sc.BetSummaryOut(**summary(bets)),
    )


@router.post("/bets/settle-auto", response_model=dict)
def settle_auto(session: Session = Depends(get_session)) -> dict:
    """Auto-grade open match-market bets from finished fixtures' full-time scores.
    Player props and ungradeable bets are left open (never guessed)."""
    from app.services.bets_service import settle_open_match_bets

    return settle_open_match_bets(session)


@router.get("/calibration", response_model=dict)
def calibration(session: Session = Depends(get_session)) -> dict:
    """Model reliability: the cached LOO backtest (spine vs reality) + live ledger
    calibration (what the model said vs what settled bets did). Honest, not faked —
    backtest is null until `cli.py calibrate` has run."""
    from app.services.bets_service import list_bets
    from app.services.calibration_service import latest_backtest, ledger_calibration

    return {
        "backtest": latest_backtest(session),
        "ledger": ledger_calibration(list_bets(session)),
    }


@router.post("/bets/capture-closing", response_model=dict)
def capture_closing(session: Session = Depends(get_session)) -> dict:
    """Snapshot current de-vigged prices as the closing line and compute CLV per
    bet. Re-runnable; best run near each kickoff for the true close."""
    from app.services.bets_service import capture_closing_lines

    return capture_closing_lines(session)


@router.post("/bets/{bet_id}/settle", response_model=sc.BetOut)
def settle_bet_route(
    bet_id: int, body: sc.BetResult, session: Session = Depends(get_session)
) -> sc.BetOut:
    """Manually grade a bet (won/lost/void), or 'open' to undo a settlement."""
    from app.services.bets_service import settle_bet_manual

    bet = settle_bet_manual(session, bet_id, body.result)
    if bet is None:
        raise HTTPException(404, "bet not found or invalid result")
    return sc.BetOut.model_validate(bet)


@router.delete("/bets/{bet_id}", response_model=dict)
def delete_bet_route(bet_id: int, session: Session = Depends(get_session)) -> dict:
    """Remove a bet (e.g. logged by mistake)."""
    from app.services.bets_service import delete_bet

    if not delete_bet(session, bet_id):
        raise HTTPException(404, "bet not found")
    return {"deleted": bet_id}


# --- Predicted bracket (a for-fun wallchart, not a bet input) ----------------
@router.get("/bracket", response_model=dict)
def bracket(session: Session = Depends(get_session)) -> dict:
    """Predicted World Cup wallchart: real group results blended with simulated
    remaining matches, then the official knockout bracket simulated to a champion.
    Stable across reloads; re-roll via the resimulate endpoints."""
    from app.services.bracket_service import get_bracket

    return get_bracket(session)


@router.post("/bracket/resimulate", response_model=dict)
def bracket_resimulate(session: Session = Depends(get_session)) -> dict:
    """Re-roll the whole bracket (fresh seed)."""
    from app.services.bracket_service import resimulate_all

    return resimulate_all(session)


@router.post("/bracket/resimulate/group/{label}", response_model=dict)
def bracket_resimulate_group(
    label: str, session: Session = Depends(get_session)
) -> dict:
    """Re-roll one group's unplayed matches (real results stay locked)."""
    from app.services.bracket_service import resimulate_group

    return resimulate_group(session, label)


@router.post("/bracket/resimulate/match/{match_no}", response_model=dict)
def bracket_resimulate_match(
    match_no: int, session: Session = Depends(get_session)
) -> dict:
    """Re-roll one knockout match (cascades to the matches it feeds)."""
    from app.services.bracket_service import resimulate_match

    return resimulate_match(session, match_no)
