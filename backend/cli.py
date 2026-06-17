"""worldcupseer ingestion CLI.

Examples (run from backend/ with the venv active):
    python cli.py init-db
    python cli.py status
    python cli.py fixtures                       # World Cup fixtures (API-Football)
    python cli.py lineups 1234567                # one fixture's lineups
    python cli.py lineups-upcoming --hours 72    # lineups for fixtures kicking off soon
    python cli.py odds                           # match-market odds (The Odds API)
    python cli.py fbref-players --leagues "ENG-Premier League" --seasons 2425
    python cli.py fbref-teams   --leagues "ENG-Premier League" --seasons 2425
    python cli.py statsbomb-list                 # World Cups in StatsBomb open data
    python cli.py statsbomb-ingest 43 3          # competition_id season_id (free, no key)
    python cli.py manual-odds --market anytime_goalscorer --selection "Mbappe" --price 2.5

StatsBomb open data needs no API key, so `statsbomb-list` / `statsbomb-ingest`
prove the full ingest -> normalise -> store pipeline with real data immediately.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import typer
from sqlalchemy import select

from app.config import get_settings
from app.db.database import init_db, session_scope
from app.db.models import Fixture
from app.ingestion import (
    api_football,
    elo_source,
    odds_api,
    soccerdata_source,
    statsbomb_source,
)

app = typer.Typer(add_completion=False, help="worldcupseer data ingestion CLI")


@app.command("init-db")
def cmd_init_db() -> None:
    """Create the SQLite schema."""
    init_db()
    typer.echo("Schema created / verified.")


@app.command("status")
def cmd_status() -> None:
    """Show which sources are configured."""
    s = get_settings()
    typer.echo(f"DB:            {s.database_url}")
    typer.echo(f"API-Football:  {'configured' if s.has_api_football else 'NO KEY'} "
               f"(budget {s.api_football_daily_budget}/day)")
    typer.echo(f"Odds API:      {'configured' if s.has_odds_api else 'NO KEY'} "
               f"(budget {s.odds_api_daily_budget}/day, books={s.odds_bookmaker_list})")
    typer.echo(f"Anthropic:     {'configured' if s.has_anthropic else 'NO KEY'} "
               f"(model {s.anthropic_model})")
    typer.echo(f"soccerdata:    {'available' if soccerdata_source.available() else 'UNAVAILABLE'}")
    typer.echo(f"statsbombpy:   {'available' if statsbomb_source.available() else 'UNAVAILABLE'}")


@app.command("fixtures")
def cmd_fixtures(
    season: int = typer.Option(None, help="Season start year (free tier: 2022-2024)"),
    league: int = typer.Option(None, help="League id (World Cup = 1)"),
) -> None:
    """Ingest the World Cup fixture list from API-Football (1 request)."""
    init_db()
    with session_scope() as session:
        n = api_football.ingest_fixtures(session, league_id=league, season=season)
    typer.echo(f"Fixtures written: {n}")


@app.command("wc2026-player-stats")
def cmd_wc2026_player_stats(
    refresh: bool = typer.Option(False, help="Re-fetch fixtures already ingested"),
) -> None:
    """Pull per-player lines for finished WC2026 fixtures (1 request each) and
    aggregate into live 'wc2026' per-90 rates — the most direct form. Also the data
    that auto-settles player-prop bets."""
    init_db()
    with session_scope() as session:
        report = api_football.ingest_wc2026_player_stats(session, refresh=refresh)
    typer.echo(
        f"WC2026 player stats — fixtures ingested: {report['fixtures_ingested']}"
        f"/{report['finished_fixtures']} finished; player rows: {report['player_rows']}; "
        f"wc2026 rates: {report['wc2026_rates']}"
    )


@app.command("settle-bets")
def cmd_settle_bets() -> None:
    """Auto-grade open bets from finished fixtures (match markets from the score,
    player props from real lines). No API calls — pure local accounting."""
    from app.services.bets_service import settle_open_match_bets

    init_db()
    with session_scope() as session:
        report = settle_open_match_bets(session)
    typer.echo(
        f"Bets settled: {report['settled']} (skipped {report['skipped']}, "
        f"open before {report['open_before']})"
    )


@app.command("capture-closing")
def cmd_capture_closing() -> None:
    """Snapshot current de-vigged prices as the closing line for every logged bet
    and compute CLV. No API calls — reads already-stored odds (refresh odds first,
    near kickoff, for a true close)."""
    from app.services.bets_service import capture_closing_lines

    init_db()
    with session_scope() as session:
        report = capture_closing_lines(session)
    typer.echo(
        f"Closing lines captured: {report['captured']}/{report['total']} bets"
    )


@app.command("team-stats")
def cmd_team_stats(
    season: int = typer.Option(None, help="Season start year"),
    league: int = typer.Option(None, help="League id (World Cup = 1)"),
) -> None:
    """Ingest national-team season stats (goals for/against, cards) from API-Football.

    One request per team. Powers automatic edges on match-total-goals (and team
    cards) markets. Corners/fouls aren't in API-Football team stats — those models
    fall back to other sources (e.g. StatsBomb) where present.
    """
    init_db()
    with session_scope() as session:
        n = api_football.ingest_team_statistics(session, league_id=league, season=season)
    typer.echo(f"Team-rate rows written: {n}")


@app.command("player-stats")
def cmd_player_stats(
    league: int = typer.Option(..., help="API-Football league id"),
    season: int = typer.Option(..., help="Season start year"),
    label: str = typer.Option(None, help="competition label to store"),
) -> None:
    """Ingest per-player season stats for a league (national-role fouls/shots/etc.)."""
    init_db()
    with session_scope() as session:
        n = api_football.ingest_player_statistics(
            session, league_id=league, season=season, competition_label=label
        )
    typer.echo(f"Player-stat rows written: {n}")


@app.command("wcq-player-stats")
def cmd_wcq_player_stats() -> None:
    """Ingest WC-qualifier player stats across all confederations — every squad
    player's national-role form (fouls, shots, goals, cards, minutes)."""
    init_db()
    # (league_id, season, label) for the 2026 qualifying cycle.
    wcq = [
        (32, 2024, "WCQ-Europe"), (34, 2026, "WCQ-South America"),
        (30, 2026, "WCQ-Asia"), (29, 2023, "WCQ-Africa"),
        (31, 2026, "WCQ-CONCACAF"), (33, 2026, "WCQ-Oceania"),
        (37, 2026, "WCQ-Playoff"),
    ]
    total = 0
    with session_scope() as session:
        for lid, season, label in wcq:
            try:
                n = api_football.ingest_player_statistics(
                    session, league_id=lid, season=season, competition_label=label
                )
                typer.echo(f"  {label} ({season}): {n}")
                total += n
            except Exception as exc:  # noqa: BLE001
                typer.echo(f"  {label}: FAILED ({type(exc).__name__}: {exc})")
    typer.echo(f"Total WCQ player-stat rows: {total}")


@app.command("squads")
def cmd_squads(
    season: int = typer.Option(None),
    league: int = typer.Option(None),
) -> None:
    """Ingest every World Cup team's squad (players + positions) from API-Football.

    Needed for the fixture player board (who'll score / commit fouls). One request
    per team; squads change rarely, so run occasionally.
    """
    init_db()
    with session_scope() as session:
        n = api_football.ingest_squads(session, league_id=league, season=season)
    typer.echo(f"Squad players written: {n}")


@app.command("team-form")
def cmd_team_form(
    last: int = typer.Option(10, help="Recent matches per team to pull"),
    halflife: float = typer.Option(365.0, help="Recency half-life in days"),
    season: int = typer.Option(None),
    league: int = typer.Option(None),
) -> None:
    """Ingest recent form (all competitions) and fit opponent-adjusted strengths.

    One request per team. Captures friendlies, qualifiers, Euros/AFCON/Copa, etc.,
    weights recent games more, and adjusts for opponent strength. This is the
    freshest national-team rate source; the value layer prefers it.
    """
    init_db()
    with session_scope() as session:
        n = api_football.ingest_team_form(
            session, league_id=league, season=season, last=last, halflife_days=halflife
        )
    typer.echo(f"Form-rate rows written: {n}")


@app.command("groups")
def cmd_groups(
    season: int = typer.Option(None),
    league: int = typer.Option(None),
) -> None:
    """Ingest the official group draw (team -> Group A–L) from API-Football standings.

    One request. Authoritative group labels for the predicted-bracket wallchart —
    fixtures only carry a matchday number, so this maps each team to its group."""
    init_db()
    with session_scope() as session:
        n = api_football.ingest_team_groups(session, league_id=league, season=season)
    typer.echo(f"Group-label rows written: {n}")


@app.command("lineups")
def cmd_lineups(fixture_id: int) -> None:
    """Ingest lineups for one fixture (1 request)."""
    init_db()
    with session_scope() as session:
        n = api_football.ingest_lineups(session, fixture_id)
    typer.echo(f"Lineup rows written: {n}")


@app.command("lineups-upcoming")
def cmd_lineups_upcoming(hours: int = typer.Option(72, help="Look-ahead window")) -> None:
    """Ingest lineups for fixtures kicking off within the next N hours."""
    init_db()
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(hours=hours)
    with session_scope() as session:
        fixtures = session.execute(
            select(Fixture).where(
                Fixture.kickoff_utc.is_not(None),
                Fixture.kickoff_utc >= now,
                Fixture.kickoff_utc <= horizon,
            )
        ).scalars().all()
        if not fixtures:
            typer.echo("No upcoming fixtures in window (ingest fixtures first?).")
            raise typer.Exit()
        total = 0
        for fx in fixtures:
            total += api_football.ingest_lineups(session, fx.id)
    typer.echo(f"Processed {len(fixtures)} fixtures, {total} lineup rows.")


@app.command("odds")
def cmd_odds() -> None:
    """Find the World Cup sport key and ingest match-market odds."""
    init_db()
    with session_scope() as session:
        key = odds_api.find_worldcup_sport_key(session)
        if not key:
            typer.echo("No World Cup sport key active yet (or no Odds API key).")
            raise typer.Exit()
        typer.echo(f"Sport key: {key}")
        n = odds_api.ingest_match_odds(session, key)
    typer.echo(f"Odds rows written: {n} (fixtures seeded from events as needed)")


@app.command("elo")
def cmd_elo() -> None:
    """Ingest World Football Elo ratings (eloratings.net) — the cross-confederation
    strength anchor for the goal model. Free, no API key; two requests."""
    init_db()
    with session_scope() as session:
        n = elo_source.ingest_elo_ratings(session)
    typer.echo(f"Elo rows written: {n}")


@app.command("refresh-today")
def cmd_refresh_today(
    hours: float = typer.Option(18.0, help="Window for richer per-event markets"),
    markets: str = typer.Option("totals,btts", help="Per-event markets to fetch"),
    with_form: bool = typer.Option(True, help="Also refresh national-team form"),
) -> None:
    """One command for matchday: h2h odds (all games), richer markets for games in
    the window, and (optionally) refreshed national-team form. Budget-friendly.
    """
    init_db()
    mlist = [m.strip() for m in markets.split(",") if m.strip()]
    with session_scope() as session:
        def step(label, fn):
            try:
                n = fn()
                typer.echo(f"  {label}: {n}")
            except Exception as exc:  # noqa: BLE001 — keep going through the steps
                typer.echo(f"  {label}: FAILED ({type(exc).__name__}: {exc})")

        typer.echo("Refreshing today's data:")
        key = odds_api.find_worldcup_sport_key(session)
        if key:
            step("h2h odds (all games)", lambda: odds_api.ingest_match_odds(session, key))
            step(f"per-event {markets} (next {hours:.0f}h)",
                 lambda: odds_api.ingest_event_odds(session, key, window_hours=hours, markets=mlist))
        else:
            typer.echo("  odds: no World Cup sport key active")
        # Live World Cup player stats (current-tournament national-role form),
        # grows each matchday and is the most current player source.
        step("WC2026 player stats", lambda: api_football.ingest_player_statistics(
            session, league_id=get_settings().worldcup_league_id,
            season=get_settings().worldcup_season, competition_label="WC2026"))
        if with_form:
            step("national-team form", lambda: api_football.ingest_team_form(session))
        # Cross-confederation strength anchor (free, no key) — corrects the goal
        # split between teams whose rates come from different-strength pools.
        step("Elo ratings", lambda: elo_source.ingest_elo_ratings(session))
    typer.echo("Done. Reload the app to see updated edges.")


@app.command("event-odds")
def cmd_event_odds(
    hours: float = typer.Option(24.0, help="Only fetch games kicking off within N hours"),
    markets: str = typer.Option("totals,btts", help="Comma-separated markets"),
) -> None:
    """Fetch richer markets (totals, BTTS) for games in a time window only.

    Stays inside the daily credit budget: free events list -> per-event odds for
    just the upcoming games. Cost is roughly (markets x regions) credits per game.
    """
    init_db()
    mlist = [m.strip() for m in markets.split(",") if m.strip()]
    with session_scope() as session:
        n = odds_api.ingest_event_odds(session, window_hours=hours, markets=mlist)
    typer.echo(f"Event-odds rows written: {n}")


@app.command("devig")
def cmd_devig(fixture_id: int) -> None:
    """Show de-vigged fair probabilities for a fixture's stored bookmaker odds."""
    from app.services.odds_service import devig_fixture

    init_db()
    with session_scope() as session:
        markets = devig_fixture(session, fixture_id)
    if not markets:
        typer.echo("No stored odds for that fixture.")
        raise typer.Exit()
    for m in markets:
        tag = "de-vigged" if m.devigged else "single-sided (raw)"
        ovr = f" overround={m.overround}" if m.overround is not None else ""
        typer.echo(f"\n[{m.bookmaker}] {m.market}" + (f" @{m.line}" if m.line is not None else "")
                   + f"  ({tag}{ovr})")
        for o in m.outcomes:
            typer.echo(f"    {o.selection[:24]:24} {o.price_decimal:>6}  implied {o.implied:.3f}  fair {o.fair:.3f}")


@app.command("fbref-players")
def cmd_fbref_players(
    leagues: str = typer.Option(..., help='e.g. "ENG-Premier League"'),
    seasons: str = typer.Option(..., help='e.g. 2425 or "2024-2025"'),
) -> None:
    """Ingest FBref player season rates."""
    init_db()
    with session_scope() as session:
        n = soccerdata_source.ingest_fbref_player_rates(session, leagues, seasons)
    typer.echo(f"Player rate rows written: {n}")


@app.command("understat-players")
def cmd_understat_players(
    leagues: str = typer.Option("ENG-Premier League,ESP-La Liga,ITA-Serie A,GER-Bundesliga,FRA-Ligue 1"),
    seasons: str = typer.Option("2526"),
) -> None:
    """Ingest Understat player xG/xA (the xG-native source) for current-season form.

    Backfills real xG into the player board where FBref's free tables don't carry it.
    """
    init_db()
    llist = [l.strip() for l in leagues.split(",") if l.strip()]
    with session_scope() as session:
        n = soccerdata_source.ingest_understat_player_rates(session, llist, seasons)
    typer.echo(f"Understat player rate rows written: {n}")


@app.command("fbref-teams")
def cmd_fbref_teams(
    leagues: str = typer.Option(..., help='e.g. "ENG-Premier League"'),
    seasons: str = typer.Option(..., help='e.g. 2425'),
) -> None:
    """Ingest FBref team season rates."""
    init_db()
    with session_scope() as session:
        n = soccerdata_source.ingest_fbref_team_rates(session, leagues, seasons)
    typer.echo(f"Team rate rows written: {n}")


@app.command("statsbomb-list")
def cmd_statsbomb_list() -> None:
    """List World Cup competitions available in StatsBomb open data."""
    if not statsbomb_source.available():
        typer.echo("statsbombpy not available.")
        raise typer.Exit()
    for wc in statsbomb_source.list_worldcups():
        typer.echo(
            f"competition_id={wc['competition_id']} season_id={wc['season_id']} "
            f"-> {wc['competition_name']} {wc['season_name']}"
        )


@app.command("statsbomb-ingest")
def cmd_statsbomb_ingest(competition_id: int, season_id: int) -> None:
    """Aggregate one World Cup edition from StatsBomb open data (no API key)."""
    init_db()
    with session_scope() as session:
        n = statsbomb_source.ingest_worldcup_aggregates(session, competition_id, season_id)
    typer.echo(f"Calibration rate rows written: {n}")


@app.command("props")
def cmd_props(
    player: str = typer.Option(..., help="Player name (fuzzy via name_key)"),
    opponent: str = typer.Option(None, help="Opponent team name"),
    source: str = typer.Option("statsbomb"),
    competition: str = typer.Option("International - FIFA World Cup"),
    season: str = typer.Option("2022"),
    minutes: float = typer.Option(90.0, help="Expected minutes"),
) -> None:
    """Run all player prop models for one player (inspect the chain on real data)."""
    from app.ingestion.util import name_key
    from app.services.props_service import player_props

    init_db()
    with session_scope() as session:
        results = player_props(
            session,
            player_name_key=name_key(player),
            source=source,
            competition=competition,
            season=season,
            opponent_team_key=name_key(opponent) if opponent else None,
            expected_minutes=minutes,
        )
    if not results:
        typer.echo("No rates found for that player/source/competition/season.")
        raise typer.Exit()
    for r in results:
        if r.insufficient:
            typer.echo(f"{r.market:20} {r.selection[:20]:20} INSUFFICIENT: {r.notes[0]}")
        else:
            line = f"@{r.line}" if r.line is not None else ""
            typer.echo(
                f"{r.market:20} {r.selection[:20]:20} {line:6} "
                f"P={r.probability:.3f} E[x]={r.expected:.2f} conf={r.confidence}"
            )


@app.command("wc-matches")
def cmd_wc_matches(
    competition_id: int = typer.Argument(43),
    season_id: int = typer.Argument(106),
    grep: str = typer.Option(None, help="Filter by team name"),
) -> None:
    """List matches (id + teams) for a World Cup edition."""
    from app.ingestion import statsbomb_source
    for m in statsbomb_source.list_match_fixtures(competition_id, season_id):
        line = f"{m['match_id']}  {m['home']} v {m['away']}  ({m['stage']})"
        if not grep or grep.lower() in line.lower():
            typer.echo(line)


@app.command("duels")
def cmd_duels(
    match_id: int,
    source: str = typer.Option("statsbomb"),
    competition: str = typer.Option("International - FIFA World Cup"),
    season: str = typer.Option("2022"),
) -> None:
    """Build positional duels for a StatsBomb match and show foul/card elevation."""
    from app.ingestion import statsbomb_source
    from app.services.matchup_service import build_match_duels

    init_db()
    lineups = statsbomb_source.match_starting_positions(match_id)
    if len(lineups) != 2:
        typer.echo("Could not read two starting XIs for that match.")
        raise typer.Exit()
    (home_team, home_lineup), (away_team, away_lineup) = list(lineups.items())
    with session_scope() as session:
        results = build_match_duels(
            session,
            home_team=home_team, away_team=away_team,
            home_lineup=home_lineup, away_lineup=away_lineup,
            source=source, competition=competition, season=season,
        )
    typer.echo(f"\n{home_team} v {away_team} — {len(results)} duels (most fouls first)\n")
    for r in results:
        d = r.duel
        if r.defender_fouls.insufficient:
            continue
        fp = r.defender_fouls
        cp = r.defender_card
        cardp = f"{cp.probability:.2f}" if not cp.insufficient else "n/a"
        typer.echo(
            f"[{d.kind:14}] {d.defender.name[:20]:20} ({d.defender_team[:11]:11}) "
            f"vs {d.attacker.name[:18]:18} | "
            f"fouls E={fp.expected:.2f} (solo {r.solo_fouls_expected:.2f}, "
            f"{r.elevation:+.0%}) P(>{fp.line})={fp.probability:.2f} P(card)={cardp}"
        )


@app.command("calibrate")
def cmd_calibrate(
    competition_id: int = typer.Argument(43),
    season_id: int = typer.Argument(106),
) -> None:
    """LOO backtest of the models against a World Cup; prints an honest report and
    caches it so the UI's Calibration panel can show it without re-running."""
    from app.models.calibration import backtest_worldcup
    from app.services.calibration_service import save_backtest

    init_db()
    report = backtest_worldcup(competition_id, season_id)
    with session_scope() as session:
        save_backtest(session, competition_id, season_id, report)
    for prop, cal in report.items():
        typer.echo(f"\n=== {prop} ===")
        if cal.n == 0:
            typer.echo(f"  {cal.note}")
            continue
        typer.echo(
            f"  n={cal.n}  base_rate={cal.base_rate}  mean_pred={cal.mean_pred}  "
            f"Brier={cal.brier}  LogLoss={cal.log_loss}"
        )
        typer.echo(f"  {cal.note}")
        typer.echo("  calibration (pred bucket -> observed):")
        for b in cal.buckets:
            typer.echo(
                f"    {b['range']}  n={b['n']:4}  mean_pred={b['mean_pred']:.3f}  "
                f"observed={b['observed']:.3f}"
            )


@app.command("value")
def cmd_value(
    player: str = typer.Option(..., help="Player name"),
    market: str = typer.Option(..., help="e.g. shots / shots_on_target / anytime_goalscorer / player_fouls"),
    over_odds: float = typer.Option(..., help="Decimal odds for the side the model prices (Over/Yes)"),
    under_odds: float = typer.Option(None, help="Complement odds (Under/No) to remove the vig"),
    line: float = typer.Option(None, help="Line (e.g. 1.5 for shots)"),
    opponent: str = typer.Option(None),
    minutes: float = typer.Option(90.0),
    explain: bool = typer.Option(False, help="Add an LLM write-up (needs ANTHROPIC_API_KEY)"),
    source: str = typer.Option("statsbomb"),
    competition: str = typer.Option("International - FIFA World Cup"),
    season: str = typer.Option("2022"),
) -> None:
    """Assess value: model probability vs a (de-vigged) bookmaker price."""
    from app.services.value_service import assess_player_market

    init_db()
    with session_scope() as session:
        a = assess_player_market(
            session, player=player, market=market, over_odds=over_odds,
            under_odds=under_odds, line=line, opponent=opponent,
            source=source, competition=competition, season=season,
            expected_minutes=minutes, explain=explain,
        )
    if a is None:
        typer.echo("No model probability for that player/market (insufficient data?).")
        raise typer.Exit()
    flag = "VALUE +EV" if a.is_value else "no value"
    typer.echo(f"\n{a.selection} — {a.market}" + (f" @{a.line}" if a.line else ""))
    typer.echo(f"  model      {a.model_probability:.3f}   conf={a.confidence}")
    typer.echo(f"  PP odds    {a.decimal_odds}  (implied {a.implied_probability:.3f})")
    if a.devigged:
        typer.echo(f"  fair (de-vig) {a.fair_probability:.3f}  overround {a.overround:.3f}")
    else:
        typer.echo(f"  fair       {a.fair_probability:.3f}  (single-sided, vig NOT removed)")
    typer.echo(f"  EDGE       {a.edge:+.3f}   EV/unit {a.ev_per_unit:+.3f}   [{flag}]")
    if a.suggested_stake is not None:
        typer.echo(f"  stake      {a.suggested_stake:.2f} ({a.kelly_multiplier:g}xKelly of {a.full_kelly_fraction:.3f})")
    for n in a.notes:
        typer.echo(f"  note: {n}")
    if a.summary:
        typer.echo(f"\n  write-up: {a.summary}")
    elif explain:
        typer.echo("\n  (no write-up: ANTHROPIC_API_KEY not set or LLM unavailable)")


@app.command("parse-news")
def cmd_parse_news(text: str = typer.Argument(..., help="Free-text team news to structure")) -> None:
    """Structure pasted team-news text into availability/minutes factors via the LLM."""
    from app.llm.summaries import structure_injury_text

    init_db()
    with session_scope() as session:
        result = structure_injury_text(session, text)
    if result is None:
        typer.echo("No structured output (ANTHROPIC_API_KEY not set or unparseable).")
        raise typer.Exit()
    import json as _json
    typer.echo(_json.dumps(result, indent=2))


@app.command("manual-odds")
def cmd_manual_odds(
    market: str = typer.Option(...),
    selection: str = typer.Option(...),
    price: float = typer.Option(..., help="Decimal odds"),
    fixture_id: int = typer.Option(None),
    line: float = typer.Option(None),
    bookmaker: str = typer.Option("paddypower"),
) -> None:
    """Record a hand-entered bookmaker price (e.g. a Paddy Power player prop)."""
    init_db()
    with session_scope() as session:
        new_id = odds_api.record_manual_odds(
            session, fixture_id=fixture_id, market=market, selection=selection,
            price_decimal=price, line=line, bookmaker=bookmaker,
        )
    typer.echo(f"Recorded manual odds id={new_id}")


if __name__ == "__main__":
    app()
