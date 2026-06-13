"""API-Football ingestion: fixtures, teams, and lineups.

Free tier = 100 requests/day, so this module is deliberately frugal:
- One request pulls the entire World Cup fixture list for a season.
- Lineups are fetched per-fixture only when asked (and only near kickoff in
  scheduled use), each guarded by the daily budget.
Player *rates* are NOT pulled here (they'd cost one paginated request per team);
those come from soccerdata (FBref/Understat), which is free. API-Football's role
is the authoritative fixture/lineup/venue/referee backbone.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from sqlalchemy import select

from app.config import Settings, get_settings
from app.db.models import Fixture, LineupEntry, Player, Team, TeamRate
from app.ingestion.budget import BudgetExceeded, remaining, reserve
from app.ingestion.http_client import RateLimitedClient
from app.ingestion.logging import ingestion_run
from app.ingestion.util import name_key, to_float, to_int

SOURCE = "api-football"
_RAPIDAPI_HOST_SUFFIX = "rapidapi.com"


def _client(settings: Settings) -> RateLimitedClient:
    host = settings.api_football_host
    base_url = f"https://{host}"
    if host.endswith(_RAPIDAPI_HOST_SUFFIX):
        headers = {
            "x-rapidapi-key": settings.api_football_key,
            "x-rapidapi-host": host,
        }
    else:
        headers = {"x-apisports-key": settings.api_football_key}
    # ~1s between calls is courteous and irrelevant to the free daily cap.
    return RateLimitedClient(base_url=base_url, headers=headers, min_interval_s=1.0)


def _path(settings: Settings, endpoint: str) -> str:
    """Endpoint path. The RapidAPI host needs a /v3 prefix; the direct api-sports
    host carries the version in its subdomain (v3.football.api-sports.io), so its
    paths are bare (/fixtures, not /v3/fixtures)."""
    prefix = "/v3" if settings.api_football_host.endswith(_RAPIDAPI_HOST_SUFFIX) else ""
    return f"{prefix}{endpoint}"


def _parse_kickoff(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None


def _upsert_team(session: Session, raw: dict) -> int | None:
    tid = raw.get("id")
    if tid is None:
        return None
    team = session.get(Team, tid)
    is_new = team is None
    if is_new:
        team = Team(id=tid)
        session.add(team)
    team.name = raw.get("name") or team.name or f"team-{tid}"
    team.logo_url = raw.get("logo")
    team.source = SOURCE
    if is_new:
        # Flush (after fields are set) so a repeat reference to the same team in
        # another fixture finds it — autoflush is off, so get() wouldn't see a
        # still-pending insert, and we'd add a duplicate primary key.
        session.flush()
    return tid


def ingest_fixtures(session: Session, *, league_id: int | None = None,
                    season: int | None = None) -> int:
    """Pull the full World Cup fixture list (1 request). Returns rows written."""
    settings = get_settings()
    league_id = league_id or settings.worldcup_league_id
    season = season or settings.worldcup_season

    with ingestion_run(session, SOURCE, "fixtures") as result:
        if not settings.has_api_football:
            result.status = "skipped"
            result.message = "API_FOOTBALL_KEY not set"
            return 0
        try:
            reserve(session, SOURCE, settings.api_football_daily_budget, 1)
        except BudgetExceeded as exc:
            result.status = "skipped"
            result.message = str(exc)
            return 0

        with _client(settings) as client:
            payload = client.get_json(
                _path(settings, "/fixtures"),
                params={"league": league_id, "season": season},
            )
        result.requests_used = 1

        items = payload.get("response", []) or []
        written = 0
        for item in items:
            fx = item.get("fixture", {})
            lg = item.get("league", {})
            teams = item.get("teams", {})
            goals = item.get("goals", {})
            venue = fx.get("venue", {}) or {}
            status = fx.get("status", {}) or {}

            fid = fx.get("id")
            if fid is None:
                continue

            home_id = _upsert_team(session, teams.get("home", {}) or {})
            away_id = _upsert_team(session, teams.get("away", {}) or {})

            fixture = session.get(Fixture, fid)
            if fixture is None:
                fixture = Fixture(id=fid)
                session.add(fixture)
            fixture.league_id = lg.get("id", league_id)
            fixture.season = lg.get("season", season)
            fixture.round = lg.get("round")
            fixture.kickoff_utc = _parse_kickoff(fx.get("date"))
            fixture.status_short = status.get("short")
            fixture.status_long = status.get("long")
            fixture.venue_name = venue.get("name")
            fixture.venue_city = venue.get("city")
            fixture.referee = fx.get("referee")
            fixture.home_team_id = home_id
            fixture.away_team_id = away_id
            fixture.home_goals = goals.get("home")
            fixture.away_goals = goals.get("away")
            fixture.source = SOURCE
            written += 1

        session.commit()
        result.rows_written = written
        if not items:
            result.status = "partial"
            result.message = "API returned 0 fixtures (season not yet scheduled?)"
        return written


def ingest_lineups(session: Session, fixture_id: int) -> int:
    """Pull confirmed/probable lineups for one fixture (1 request)."""
    settings = get_settings()
    with ingestion_run(session, SOURCE, f"lineups:{fixture_id}") as result:
        if not settings.has_api_football:
            result.status = "skipped"
            result.message = "API_FOOTBALL_KEY not set"
            return 0
        try:
            reserve(session, SOURCE, settings.api_football_daily_budget, 1)
        except BudgetExceeded as exc:
            result.status = "skipped"
            result.message = str(exc)
            return 0

        with _client(settings) as client:
            payload = client.get_json(
                _path(settings, "/fixtures/lineups"), params={"fixture": fixture_id}
            )
        result.requests_used = 1

        teams = payload.get("response", []) or []
        # Replace existing lineup rows for this fixture (lineups change pre-kickoff).
        session.query(LineupEntry).filter(
            LineupEntry.fixture_id == fixture_id
        ).delete()

        written = 0
        for team_block in teams:
            team_raw = team_block.get("team", {}) or {}
            team_id = _upsert_team(session, team_raw)
            formation = team_block.get("formation")
            for grouping, is_starter in (("startXI", True), ("substitutes", False)):
                for entry in team_block.get(grouping, []) or []:
                    p = entry.get("player", {}) or {}
                    pid = p.get("id")
                    if pid is not None:
                        _ensure_player(session, pid, p.get("name"), team_id)
                    session.add(
                        LineupEntry(
                            fixture_id=fixture_id,
                            team_id=team_id,
                            player_id=pid,
                            player_name=p.get("name"),
                            formation=formation,
                            is_starter=is_starter,
                            grid=p.get("grid"),
                            position=p.get("pos"),
                            shirt_number=to_int(p.get("number")),
                            is_confirmed=False,  # API doesn't flag; treated as probable
                            source=SOURCE,
                        )
                    )
                    written += 1
        session.commit()
        result.rows_written = written
        if not teams:
            result.status = "partial"
            result.message = "No lineup published yet for this fixture"
        return written


def _ensure_player(session: Session, pid: int, name: str | None, team_id: int | None) -> None:
    player = session.get(Player, pid)
    if player is None:
        player = Player(id=pid)
        session.add(player)
    if name:
        player.name = name
        player.name_key = name_key(name)
    if team_id is not None:
        player.team_id = team_id
    player.source = SOURCE


def _sum_card_totals(card_block: dict | None) -> int | None:
    """Sum 'total' across API-Football's by-minute card intervals. None if absent."""
    if not isinstance(card_block, dict):
        return None
    total = 0
    seen = False
    for interval in card_block.values():
        if isinstance(interval, dict) and interval.get("total") is not None:
            total += int(interval["total"])
            seen = True
    return total if seen else None


def ingest_team_statistics(
    session: Session, *, league_id: int | None = None, season: int | None = None
) -> int:
    """Pull per-team season statistics (goals for/against, cards) for every team in
    the competition and store them as TeamRate rows (source 'api-football').

    One request per team. API-Football team statistics do NOT include corners or
    fouls, so those stay NULL here — corner/foul models fall back to other sources
    (e.g. StatsBomb) where available. Per-match rates use matches played as the
    exposure (≈ per-90 for full matches).
    """
    settings = get_settings()
    league_id = league_id or settings.worldcup_league_id
    season = season or settings.worldcup_season

    with ingestion_run(session, SOURCE, "team_statistics") as result:
        if not settings.has_api_football:
            result.status = "skipped"
            result.message = "API_FOOTBALL_KEY not set"
            return 0

        # Team ids come from the already-ingested fixtures (no extra request).
        rows = session.execute(
            select(Fixture.home_team_id, Fixture.away_team_id).where(
                Fixture.league_id == league_id, Fixture.season == season
            )
        ).all()
        team_ids = sorted({t for pair in rows for t in pair if t and t > 0})
        if not team_ids:
            result.status = "partial"
            result.message = "no teams found — ingest fixtures first"
            return 0

        written = 0
        with _client(settings) as client:
            for tid in team_ids:
                if remaining(session, SOURCE, settings.api_football_daily_budget) <= 0:
                    result.status = "partial"
                    result.message = f"daily budget reached after {written} teams"
                    break
                try:
                    reserve(session, SOURCE, settings.api_football_daily_budget, 1)
                except BudgetExceeded:
                    result.status = "partial"
                    break
                payload = client.get_json(
                    _path(settings, "/teams/statistics"),
                    params={"league": league_id, "season": season, "team": tid},
                )
                result.requests_used += 1
                r = payload.get("response") or {}
                if not r:
                    continue
                team = r.get("team", {}) or {}
                matches = to_int((r.get("fixtures", {}).get("played", {}) or {}).get("total"))
                goals = r.get("goals", {}) or {}
                gf = to_int(((goals.get("for", {}) or {}).get("total", {}) or {}).get("total"))
                ga = to_int(((goals.get("against", {}) or {}).get("total", {}) or {}).get("total"))
                yellow = _sum_card_totals((r.get("cards", {}) or {}).get("yellow"))

                tname = team.get("name") or f"team-{tid}"
                rate = _get_or_make_team_rate(session, tid, name_key(tname), str(season))
                rate.team_name = tname
                rate.matches = matches
                if matches and matches > 0:
                    rate.goals_for_per90 = round(gf / matches, 4) if gf is not None else None
                    rate.goals_against_per90 = round(ga / matches, 4) if ga is not None else None
                    rate.yellow_for_per90 = round(yellow / matches, 4) if yellow is not None else None
                written += 1
            session.commit()
        result.rows_written = written
        return written


def _get_or_make_team_rate(session: Session, team_id: int, nkey: str | None,
                           season: str) -> TeamRate:
    existing = session.execute(
        select(TeamRate).where(
            TeamRate.team_id == team_id,
            TeamRate.source == SOURCE,
            TeamRate.competition == "World Cup",
            TeamRate.season == season,
        )
    ).scalar_one_or_none()
    if existing:
        return existing
    rate = TeamRate(team_id=team_id, source=SOURCE, competition="World Cup",
                    season=season, name_key=nkey)
    session.add(rate)
    session.flush()
    return rate
