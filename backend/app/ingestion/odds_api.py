"""The Odds API ingestion (match markets only) + manual odds entry.

Per the Phase 1 decision: soccer *player props* on The Odds API are US-book-centric
and do not reliably carry Paddy Power, so we only auto-ingest *match markets*
(totals, BTTS, and corner/card totals where covered) for Paddy Power. Player-prop
prices are entered manually via `record_manual_odds()` and flagged is_manual=True.

Free tier = 25 requests/day; every request is budget-guarded.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import Fixture, OddsSnapshot, Team
from app.ingestion.budget import BudgetExceeded, remaining, reserve
from app.ingestion.http_client import RateLimitedClient
from app.ingestion.logging import ingestion_run
from app.ingestion.team_aliases import canonical_team_key
from app.ingestion.util import name_key, to_float

SOURCE = "odds-api"
BASE_URL = "https://api.the-odds-api.com"

# The bulk /odds endpoint only serves featured markets and, for the World Cup,
# effectively only h2h. Keep it to h2h (1 credit for all games); richer markets
# (totals, btts, …) come from the windowed per-event sweep.
DEFAULT_MATCH_MARKETS = ["h2h"]


def _client() -> RateLimitedClient:
    return RateLimitedClient(base_url=BASE_URL, min_interval_s=1.0)


def find_worldcup_sport_key(session: Session) -> str | None:
    """Look up the active World Cup sport key (e.g. 'soccer_fifa_world_cup')."""
    settings = get_settings()
    with ingestion_run(session, SOURCE, "sports") as result:
        if not settings.has_odds_api:
            result.status = "skipped"
            result.message = "ODDS_API_KEY not set"
            return None
        # The /sports endpoint is free (doesn't count against the quota).
        with _client() as client:
            sports = client.get_json(
                "/v4/sports", params={"apiKey": settings.odds_api_key}
            )
        for s in sports:
            key = s.get("key", "")
            if "world_cup" in key and key.startswith("soccer"):
                result.message = f"found {key}"
                return key
        result.status = "partial"
        result.message = "no soccer world cup sport key active yet"
        return None


def ingest_match_odds(
    session: Session, sport_key: str, markets: list[str] | None = None
) -> int:
    """Pull match-market odds for the given sport key (1 request). Returns rows."""
    settings = get_settings()
    markets = markets or DEFAULT_MATCH_MARKETS
    with ingestion_run(session, SOURCE, f"odds:{sport_key}") as result:
        if not settings.has_odds_api:
            result.status = "skipped"
            result.message = "ODDS_API_KEY not set"
            return 0
        try:
            reserve(session, SOURCE, settings.odds_api_daily_budget, 1)
        except BudgetExceeded as exc:
            result.status = "skipped"
            result.message = str(exc)
            return 0

        params = {
            "apiKey": settings.odds_api_key,
            "regions": settings.odds_api_regions,
            "markets": ",".join(markets),
            "oddsFormat": "decimal",
            "bookmakers": ",".join(settings.odds_bookmaker_list),
        }
        with _client() as client:
            events = client.get_json(f"/v4/sports/{sport_key}/odds", params=params)
        result.requests_used = 1

        written = 0
        for event in events:
            written += _write_event_snapshots(session, event, sport_key)
        session.commit()
        result.rows_written = written
        if not events:
            result.status = "partial"
            result.message = "no events returned (no markets open yet?)"
        return written


def _write_event_snapshots(session: Session, event: dict, sport_key: str) -> int:
    """Store every priced outcome in an Odds API event (bulk or per-event shape)."""
    fixture_id = _ensure_fixture(session, event, sport_key)
    written = 0
    for bk in event.get("bookmakers", []) or []:
        book = bk.get("key", "unknown")
        for market in bk.get("markets", []) or []:
            mkey = market.get("key", "")
            for outcome in market.get("outcomes", []) or []:
                price = to_float(outcome.get("price"))
                if price is None:
                    continue
                session.add(
                    OddsSnapshot(
                        fixture_id=fixture_id,
                        bookmaker=book,
                        market=mkey,
                        selection=str(outcome.get("name", "")),
                        line=to_float(outcome.get("point")),
                        price_decimal=price,
                        is_manual=False,
                        source=SOURCE,
                    )
                )
                written += 1
    return written


# Per-event markets we can fetch in a windowed sweep (cost = markets × regions per
# event). totals -> match_total_goals edges; btts -> both-teams-to-score edges.
DEFAULT_EVENT_MARKETS = ["totals", "btts"]


def ingest_event_odds(
    session: Session,
    sport_key: str | None = None,
    *,
    window_hours: float = 24.0,
    markets: list[str] | None = None,
) -> int:
    """Fetch richer markets (totals, BTTS, …) for only the games kicking off within
    `window_hours`, to stay inside the daily credit budget.

    Uses the FREE /events endpoint to list upcoming games + ids, filters to the
    window, then spends credits only on per-event odds for those games. Cost ≈
    (markets × regions) credits per game in the window.
    """
    settings = get_settings()
    markets = markets or DEFAULT_EVENT_MARKETS
    regions = [r.strip() for r in settings.odds_api_regions.split(",") if r.strip()]
    cost_per_event = max(1, len(markets) * len(regions))

    with ingestion_run(session, SOURCE, f"event_odds:{window_hours:.0f}h") as result:
        if not settings.has_odds_api:
            result.status = "skipped"
            result.message = "ODDS_API_KEY not set"
            return 0
        sport_key = sport_key or find_worldcup_sport_key(session)
        if not sport_key:
            result.status = "partial"
            result.message = "no World Cup sport key active"
            return 0

        now = datetime.now(timezone.utc)
        horizon = now + timedelta(hours=window_hours)
        with _client() as client:
            # FREE: list upcoming events + ids.
            events = client.get_json(
                f"/v4/sports/{sport_key}/events",
                params={"apiKey": settings.odds_api_key},
            )
            in_window = []
            for e in events:
                ct = _parse_commence(e.get("commence_time"))
                if ct and now - timedelta(hours=3) <= ct <= horizon:
                    in_window.append(e)

            written = 0
            fetched = 0
            for e in in_window:
                if remaining(session, SOURCE, settings.odds_api_daily_budget) < cost_per_event:
                    result.status = "partial"
                    result.message = f"budget reached after {fetched} games"
                    break
                try:
                    reserve(session, SOURCE, settings.odds_api_daily_budget, cost_per_event)
                except BudgetExceeded:
                    result.status = "partial"
                    break
                odds = client.get_json(
                    f"/v4/sports/{sport_key}/events/{e['id']}/odds",
                    params={
                        "apiKey": settings.odds_api_key,
                        "regions": settings.odds_api_regions,
                        "markets": ",".join(markets),
                        "oddsFormat": "decimal",
                        "bookmakers": ",".join(settings.odds_bookmaker_list),
                    },
                )
                result.requests_used += cost_per_event
                fetched += 1
                written += _write_event_snapshots(session, odds, sport_key)
            session.commit()
        result.rows_written = written
        if not result.message:
            result.message = (
                f"{fetched} games in next {window_hours:.0f}h "
                f"(~{cost_per_event}/game); markets={','.join(markets)}"
            )
        return written


def _synth_id(key: str) -> int:
    """Stable negative id from a key, so seeded rows never collide with API-Football
    positive ids and re-running ingestion is idempotent."""
    return -(int(hashlib.sha1(key.encode()).hexdigest()[:9], 16) % 1_900_000_000 + 1)


def _parse_commence(commence: str | None) -> datetime | None:
    if not commence:
        return None
    try:
        return datetime.fromisoformat(commence.replace("Z", "+00:00"))
    except ValueError:
        return None


def _ensure_team(session: Session, name: str | None) -> int | None:
    """Find an existing team by canonical (alias-resolved) name, else seed one."""
    nk = canonical_team_key(name)
    if not nk:
        return None
    for t in session.execute(select(Team)).scalars():
        if canonical_team_key(t.name) == nk:
            return t.id
    tid = _synth_id(f"team:{nk}")
    if session.get(Team, tid) is None:
        session.add(Team(id=tid, name=name, national=True, source=SOURCE))
        # Flush so a repeat team across events is found (autoflush is off, and the
        # select() above won't return a still-pending insert).
        session.flush()
    return tid


def _ensure_fixture(session: Session, event: dict, sport_key: str) -> int | None:
    """Match an Odds API event to a stored fixture, or seed one from the event.

    Seeding (with a stable synthetic negative id + teams) means odds always attach
    to a queryable fixture even when no API-Football key has populated fixtures.
    """
    home_name = event.get("home_team")
    away_name = event.get("away_team")
    home, away = canonical_team_key(home_name), canonical_team_key(away_name)
    if not home or not away:
        return None
    commence = _parse_commence(event.get("commence_time"))

    # Try to match an already-ingested fixture (same teams, within a day).
    for fx in session.execute(select(Fixture)).scalars():
        h = canonical_team_key(fx.home_team.name) if fx.home_team else None
        a = canonical_team_key(fx.away_team.name) if fx.away_team else None
        if {h, a} == {home, away}:
            if commence and fx.kickoff_utc:
                # SQLite returns naive datetimes; treat stored kickoff as UTC.
                kdt = fx.kickoff_utc
                if kdt.tzinfo is None:
                    kdt = kdt.replace(tzinfo=timezone.utc)
                if abs(commence - kdt) > timedelta(days=1):
                    continue
            return fx.id

    # Seed a synthetic fixture from the event.
    home_id = _ensure_team(session, home_name)
    away_id = _ensure_team(session, away_name)
    day = commence.strftime("%Y%m%d") if commence else "tbd"
    fid = _synth_id(f"fx:{sport_key}:{min(home, away)}:{max(home, away)}:{day}")
    fixture = session.get(Fixture, fid)
    if fixture is None:
        fixture = Fixture(id=fid)
        session.add(fixture)
    fixture.league_id = 0
    fixture.season = commence.year if commence else 0
    fixture.kickoff_utc = commence
    fixture.home_team_id = home_id
    fixture.away_team_id = away_id
    fixture.neutral_venue = True
    fixture.status_short = fixture.status_short or "NS"
    fixture.source = SOURCE
    # Flush so odds rows added next can satisfy their fixture_id foreign key.
    session.flush()
    return fid


def record_manual_odds(
    session: Session,
    *,
    fixture_id: int | None,
    market: str,
    selection: str,
    price_decimal: float,
    line: float | None = None,
    bookmaker: str = "paddypower",
) -> int:
    """Record a hand-entered bookmaker price (e.g. a Paddy Power player prop).

    Returns the new OddsSnapshot id. Flagged is_manual=True so the value layer and
    UI can distinguish typed prices from API-sourced ones.

    If `fixture_id` references a fixture that doesn't exist yet, a minimal stub is
    created so the foreign key holds and the price is queryable/de-viggable.
    """
    if fixture_id is not None and session.get(Fixture, fixture_id) is None:
        session.add(
            Fixture(id=fixture_id, league_id=0, season=0, neutral_venue=True,
                    status_short="NS", source="manual")
        )
        session.flush()

    snap = OddsSnapshot(
        fixture_id=fixture_id,
        bookmaker=bookmaker,
        market=market,
        selection=selection,
        line=line,
        price_decimal=price_decimal,
        is_manual=True,
        source="manual",
    )
    session.add(snap)
    session.commit()
    return snap.id
