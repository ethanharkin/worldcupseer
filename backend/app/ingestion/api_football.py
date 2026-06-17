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

import math
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import (
    FINISHED_STATUSES,
    Fixture,
    LineupEntry,
    Player,
    PlayerMatchStat,
    PlayerRate,
    Team,
    TeamGroup,
    TeamRate,
)
from app.ingestion.budget import BudgetExceeded, remaining, reserve
from app.ingestion.http_client import RateLimitedClient
from app.ingestion.logging import ingestion_run
from app.ingestion.team_aliases import canonical_team_key
from app.ingestion.util import name_key, per90, to_float, to_int

SOURCE = "api-football"
SOURCE_FORM = "api-football-form"
# Live WC2026 per-90 rates aggregated from finished-fixture player lines. The most
# direct form — preferred over club/qualifier rates once a credible sample exists.
SOURCE_WC2026 = "wc2026"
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
        existing.fetched_at = datetime.now(timezone.utc)  # bump freshness on re-ingest
        return existing
    rate = TeamRate(team_id=team_id, source=SOURCE, competition="World Cup",
                    season=season, name_key=nkey)
    session.add(rate)
    session.flush()
    return rate


def _competition_weight(league_name: str | None) -> float:
    """Weight competitive internationals above friendlies in the form fit.

    Competitive matches (qualifiers, Nations League, continental/World finals)
    reflect a team's true level far better than friendlies, so they count more.
    """
    n = (league_name or "").lower()
    if "frien" in n:
        return 0.5
    if "world cup" in n and "qualif" not in n:
        return 1.6  # World Cup finals
    if any(k in n for k in ("euro", "copa am", "africa cup", "afcon",
                            "asian cup", "gold cup", "nations cup")):
        return 1.4  # continental finals
    if "qualif" in n:
        return 1.3  # World Cup / continental qualifiers
    if "nations league" in n:
        return 1.2
    return 1.0


def _recency_weight(date_iso: str | None, now: datetime, halflife_days: float) -> float:
    """Exponential recency weight: a match `halflife_days` old counts half as much."""
    dt = _parse_kickoff(date_iso)
    if dt is None:
        return 0.5
    age_days = max(0.0, (now - dt).total_seconds() / 86400.0)
    return 0.5 ** (age_days / halflife_days)


def ingest_team_form(
    session: Session,
    *,
    league_id: int | None = None,
    season: int | None = None,
    last: int = 10,
    halflife_days: float = 365.0,
    prior: float = 3.0,
    iterations: int = 60,
) -> int:
    """Ingest recent national-team form across ALL competitions and fit an
    opponent-adjusted attack/defence strength model.

    For each World Cup team we pull its last `last` matches (friendlies, qualifiers,
    Euros/AFCON/Copa, Nations League — whatever it last played). We pool every match
    and fit multiplicative attack/defence strengths via recency-weighted iterative
    Poisson scaling, so a team's rating reflects HOW it scored/conceded AND the
    strength of the opponents it faced. Sparse teams are shrunk toward average.

    Stored as TeamRate(source 'api-football-form') with per-90 goal rates expressed
    vs an average opponent, so the match model applies the specific-opponent factor
    exactly once. One request per team. Goals only (corners/cards aren't in the
    fixtures feed). Home advantage in the source matches is not modelled (most WC
    games are neutral) — a noted approximation.
    """
    settings = get_settings()
    league_id = league_id or settings.worldcup_league_id
    season = season or settings.worldcup_season

    with ingestion_run(session, SOURCE_FORM, "team_form") as result:
        if not settings.has_api_football:
            result.status = "skipped"
            result.message = "API_FOOTBALL_KEY not set"
            return 0

        wc_ids = sorted({
            t for row in session.execute(
                select(Fixture.home_team_id, Fixture.away_team_id).where(
                    Fixture.league_id == league_id, Fixture.season == season
                )
            ).all() for t in row if t and t > 0
        })
        if not wc_ids:
            result.status = "partial"
            result.message = "no teams — ingest fixtures first"
            return 0

        now = datetime.now(timezone.utc)
        pool: dict[int, dict] = {}  # fixture_id -> match
        names: dict[int, str] = {}

        with _client(settings) as client:
            for tid in wc_ids:
                if remaining(session, SOURCE_FORM, settings.api_football_daily_budget) <= 0:
                    result.status = "partial"
                    result.message = "daily budget reached"
                    break
                try:
                    reserve(session, SOURCE_FORM, settings.api_football_daily_budget, 1)
                except BudgetExceeded:
                    result.status = "partial"
                    break
                payload = client.get_json(
                    _path(settings, "/fixtures"), params={"team": tid, "last": last}
                )
                result.requests_used += 1
                for item in payload.get("response", []) or []:
                    fx = item.get("fixture", {}) or {}
                    fid = fx.get("id")
                    if fid is None or (fx.get("status", {}) or {}).get("short") not in FINISHED_STATUSES:
                        continue
                    g = item.get("goals", {}) or {}
                    gh, ga = g.get("home"), g.get("away")
                    if gh is None or ga is None:
                        continue
                    h = (item.get("teams", {}) or {}).get("home", {}) or {}
                    a = (item.get("teams", {}) or {}).get("away", {}) or {}
                    if h.get("id") is None or a.get("id") is None:
                        continue
                    lg_name = (item.get("league", {}) or {}).get("name", "")
                    w = _recency_weight(fx.get("date"), now, halflife_days)
                    w *= _competition_weight(lg_name)
                    pool[fid] = {"hid": h["id"], "aid": a["id"], "gh": gh, "ga": ga, "w": w}
                    names[h["id"]] = h.get("name") or names.get(h["id"], str(h["id"]))
                    names[a["id"]] = a.get("name") or names.get(a["id"], str(a["id"]))

        if not pool:
            result.status = "partial"
            result.message = "no finished recent matches returned"
            return 0

        strengths = _fit_strengths(pool, names, iterations=iterations, prior=prior)
        mu = strengths["mu"]

        written = 0
        for tid in wc_ids:
            s = strengths["teams"].get(tid)
            if not s:
                continue
            rate = _get_or_make_form_rate(session, tid, canonical_team_key(names.get(tid)), str(season))
            rate.team_name = names.get(tid)
            rate.matches = s["n"]
            rate.goals_for_per90 = round(mu * s["attack"], 4)
            rate.goals_against_per90 = round(mu * s["defence"], 4)
            rate.fetched_at = now  # bump freshness on re-fit, not just on first insert
            written += 1
        session.commit()
        result.rows_written = written
        result.message = (
            f"{len(pool)} matches pooled; opponent-adjusted, recency-weighted "
            f"(halflife {halflife_days:.0f}d), shrunk toward mean (prior {prior})"
        )
        return written


_GROUP_PREFIX = "Group "


def ingest_team_groups(
    session: Session, *, league_id: int | None = None, season: int | None = None
) -> int:
    """Ingest the official group draw (which team is in Group A–L) from API-Football
    standings — the authoritative group labels. Fixtures only carry a matchday number,
    so the bracket needs this to know which four teams make up each group. One request.

    Only the lettered groups ("Group A".."Group L") are stored; the standings feed also
    carries a "Group Stage" pseudo-row (the third-place ranking) which we skip here —
    third-place qualification is computed from simulated final standings, not scraped."""
    settings = get_settings()
    league_id = league_id or settings.worldcup_league_id
    season = season or settings.worldcup_season

    with ingestion_run(session, SOURCE, "standings") as result:
        if not settings.has_api_football:
            result.status = "skipped"
            result.message = "API_FOOTBALL_KEY not set"
            return 0
        try:
            reserve(session, SOURCE, settings.api_football_daily_budget, 1)
        except BudgetExceeded:
            result.status = "partial"
            result.message = "daily budget reached"
            return 0

        with _client(settings) as client:
            payload = client.get_json(
                _path(settings, "/standings"),
                params={"league": league_id, "season": season},
            )
        result.requests_used += 1

        resp = payload.get("response", []) or []
        groups = []
        if resp:
            groups = ((resp[0].get("league", {}) or {}).get("standings", []) or [])

        written = 0
        seen_labels = set()
        for grp in groups:
            for entry in grp or []:
                gname = entry.get("group") or ""
                if not gname.startswith(_GROUP_PREFIX):
                    continue
                label = gname[len(_GROUP_PREFIX):].strip()
                if len(label) != 1 or not label.isalpha():
                    continue  # skip "Group Stage" (thirds ranking) and any oddity
                team = entry.get("team", {}) or {}
                tid = team.get("id")
                if tid is None:
                    continue
                tname = team.get("name")
                row = session.execute(
                    select(TeamGroup).where(
                        TeamGroup.team_id == tid, TeamGroup.season == str(season)
                    )
                ).scalar_one_or_none()
                if row is None:
                    row = TeamGroup(team_id=tid, season=str(season))
                    session.add(row)
                row.team_name = tname
                row.name_key = canonical_team_key(tname) or name_key(tname)
                row.group_label = label.upper()
                row.source = SOURCE
                row.fetched_at = datetime.now(timezone.utc)
                seen_labels.add(label.upper())
                written += 1

        session.commit()
        if not written:
            result.status = "partial"
            result.message = "no lettered groups in standings (draw not published yet?)"
        else:
            result.rows_written = written
            result.message = f"{written} teams across {len(seen_labels)} groups"
        return written


def _fit_strengths(pool: dict, names: dict, *, iterations: int, prior: float) -> dict:
    """Recency-weighted iterative Poisson attack/defence fit. Returns mu + per-team
    {attack, defence, n} shrunk toward the mean by sample weight."""
    teams = set(names)
    # Per-team weighted scored/conceded + opponent lists.
    tmatches: dict[int, list[tuple]] = {t: [] for t in teams}
    tot_goal_w = tot_tm_w = 0.0
    for m in pool.values():
        h, a, gh, ga, w = m["hid"], m["aid"], m["gh"], m["ga"], m["w"]
        tmatches[h].append((a, gh, ga, w))
        tmatches[a].append((h, ga, gh, w))
        tot_goal_w += w * (gh + ga)
        tot_tm_w += w * 2
    mu = (tot_goal_w / tot_tm_w) if tot_tm_w else 1.2

    attack = {t: 1.0 for t in teams}
    defence = {t: 1.0 for t in teams}
    for _ in range(iterations):
        for t in teams:
            ms = tmatches[t]
            num_s = sum(w * sc for (_o, sc, _c, w) in ms)
            den_s = sum(w * mu * defence[o] for (o, _sc, _c, w) in ms)
            attack[t] = num_s / den_s if den_s > 0 else 1.0
            num_c = sum(w * cc for (_o, _sc, cc, w) in ms)
            den_c = sum(w * mu * attack[o] for (o, _sc, _c, w) in ms)
            defence[t] = num_c / den_c if den_c > 0 else 1.0
        for d in (attack, defence):
            mean = sum(d.values()) / len(d)
            if mean > 0:
                for t in teams:
                    d[t] /= mean

    out = {"mu": round(mu, 4), "teams": {}}
    for t in teams:
        n_eff = sum(w for (_o, _sc, _c, w) in tmatches[t])
        n_raw = len(tmatches[t])
        out["teams"][t] = {
            "attack": (attack[t] * n_eff + 1.0 * prior) / (n_eff + prior),
            "defence": (defence[t] * n_eff + 1.0 * prior) / (n_eff + prior),
            "n": n_raw,
        }
    return out


def _get_or_make_form_rate(session: Session, team_id: int, nkey: str | None,
                           season: str) -> TeamRate:
    existing = session.execute(
        select(TeamRate).where(
            TeamRate.team_id == team_id,
            TeamRate.source == SOURCE_FORM,
            TeamRate.competition == "recent",
            TeamRate.season == season,
        )
    ).scalar_one_or_none()
    if existing:
        return existing
    rate = TeamRate(team_id=team_id, source=SOURCE_FORM, competition="recent",
                    season=season, name_key=nkey)
    session.add(rate)
    session.flush()
    return rate


def ingest_squads(
    session: Session, *, league_id: int | None = None, season: int | None = None
) -> int:
    """Ingest each World Cup team's squad (players + positions) so a fixture board
    can list every candidate. One request per team. Players are upserted into the
    Player table keyed by API-Football id, with name_key for cross-source joins."""
    settings = get_settings()
    league_id = league_id or settings.worldcup_league_id
    season = season or settings.worldcup_season

    with ingestion_run(session, SOURCE, "squads") as result:
        if not settings.has_api_football:
            result.status = "skipped"
            result.message = "API_FOOTBALL_KEY not set"
            return 0
        team_ids = sorted({
            t for row in session.execute(
                select(Fixture.home_team_id, Fixture.away_team_id).where(
                    Fixture.league_id == league_id, Fixture.season == season
                )
            ).all() for t in row if t and t > 0
        })
        if not team_ids:
            result.status = "partial"
            result.message = "no teams — ingest fixtures first"
            return 0

        written = 0
        with _client(settings) as client:
            for tid in team_ids:
                if remaining(session, SOURCE, settings.api_football_daily_budget) <= 0:
                    result.status = "partial"
                    result.message = f"budget reached after {written} players"
                    break
                try:
                    reserve(session, SOURCE, settings.api_football_daily_budget, 1)
                except BudgetExceeded:
                    result.status = "partial"
                    break
                payload = client.get_json(_path(settings, "/players/squads"),
                                          params={"team": tid})
                result.requests_used += 1
                for block in payload.get("response", []) or []:
                    for p in block.get("players", []) or []:
                        pid = p.get("id")
                        if pid is None:
                            continue
                        player = session.get(Player, pid)
                        if player is None:
                            player = Player(id=pid)
                            session.add(player)
                        player.name = p.get("name") or player.name or f"player-{pid}"
                        player.name_key = name_key(player.name)
                        player.position = p.get("position")
                        player.age = to_int(p.get("age"))
                        player.photo_url = p.get("photo")
                        player.team_id = tid
                        player.source = SOURCE
                        written += 1
                session.flush()
            session.commit()
        result.rows_written = written
        return written


def ingest_player_statistics(
    session: Session, *, league_id: int, season: int, competition_label: str | None = None
) -> int:
    """Ingest per-player season statistics for a league (paginated) as PlayerRate
    rows (source 'api-football'). Used for World Cup qualifiers / the finals so every
    squad player has NATIONAL-role rates (fouls drawn/committed, shots, goals, cards,
    minutes) — coverage that club-only feeds (FBref/Understat big-5) can't give.

    No xG (API-Football lacks it) — xG still backfills from Understat/StatsBomb.
    """
    from sqlalchemy import select as _select
    settings = get_settings()
    comp = competition_label or f"league-{league_id}"

    with ingestion_run(session, SOURCE, f"player_stats:{league_id}:{season}") as result:
        if not settings.has_api_football:
            result.status = "skipped"
            result.message = "API_FOOTBALL_KEY not set"
            return 0

        written = 0
        page = 1
        with _client(settings) as client:
            while True:
                if remaining(session, SOURCE, settings.api_football_daily_budget) <= 0:
                    result.status = "partial"
                    result.message = f"budget reached after {written} players"
                    break
                try:
                    reserve(session, SOURCE, settings.api_football_daily_budget, 1)
                except BudgetExceeded:
                    result.status = "partial"
                    break
                payload = client.get_json(
                    _path(settings, "/players"),
                    params={"league": league_id, "season": season, "page": page},
                )
                result.requests_used += 1
                items = payload.get("response", []) or []
                for it in items:
                    pl = it.get("player", {}) or {}
                    pid = pl.get("id")
                    pname = pl.get("name")
                    if not pname:
                        continue
                    stats = it.get("statistics", []) or []
                    st = next((x for x in stats if (x.get("league", {}) or {}).get("id") == league_id), stats[0] if stats else None)
                    if not st:
                        continue
                    games = st.get("games", {}) or {}
                    minutes = to_int(games.get("minutes"))
                    matches = to_int(games.get("appearences"))
                    if not minutes:
                        continue
                    nkey = name_key(pname)
                    rate = _get_or_make_apifootball_player_rate(session, nkey, comp, str(season))
                    rate.player_name = pname
                    # Match by name_key; don't FK to players (qualifier players
                    # aren't all in our squads table).
                    rate.player_id = None
                    rate.team_name = (st.get("team", {}) or {}).get("name")
                    rate.minutes = minutes
                    rate.matches = matches
                    goals = st.get("goals", {}) or {}
                    shots = st.get("shots", {}) or {}
                    fouls = st.get("fouls", {}) or {}
                    cards = st.get("cards", {}) or {}
                    passes = st.get("passes", {}) or {}
                    rate.goals_per90 = per90(goals.get("total"), minutes)
                    rate.assists_per90 = per90(goals.get("assists"), minutes)
                    rate.shots_per90 = per90(shots.get("total"), minutes)
                    rate.sot_per90 = per90(shots.get("on"), minutes)
                    rate.fouls_committed_per90 = per90(fouls.get("committed"), minutes)
                    rate.fouls_drawn_per90 = per90(fouls.get("drawn"), minutes)
                    rate.yellow_per90 = per90(cards.get("yellow"), minutes)
                    rate.key_passes_per90 = per90(passes.get("key"), minutes)
                    written += 1
                paging = payload.get("paging", {}) or {}
                if page >= int(paging.get("total", 1) or 1):
                    break
                page += 1
            session.commit()
        result.rows_written = written
        return written


def _get_or_make_apifootball_player_rate(session: Session, nkey: str | None,
                                         comp: str, season: str) -> "TeamRate":
    from app.db.models import PlayerRate
    from sqlalchemy import select as _select
    existing = session.execute(
        _select(PlayerRate).where(
            PlayerRate.name_key == nkey,
            PlayerRate.source == SOURCE,
            PlayerRate.competition == comp,
            PlayerRate.season == season,
        )
    ).scalar_one_or_none()
    if existing:
        existing.fetched_at = datetime.now(timezone.utc)  # bump freshness on re-ingest
        return existing
    rate = PlayerRate(name_key=nkey, source=SOURCE, competition=comp, season=season)
    session.add(rate)
    session.flush()
    return rate


def ingest_fixture_players(session: Session, fixture_id: int) -> int:
    """Store every player's actual event line for one finished fixture
    (/fixtures/players, 1 request). Upserts PlayerMatchStat keyed (fixture, player).

    This is the source of truth for settling player-prop bets and for live WC2026
    per-90 rates. Returns the number of player rows written."""
    settings = get_settings()
    with ingestion_run(session, SOURCE, f"fixture_players:{fixture_id}") as result:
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
                _path(settings, "/fixtures/players"), params={"fixture": fixture_id}
            )
        result.requests_used = 1

        written = 0
        seen: set[str | None] = set()
        for team_block in payload.get("response", []) or []:
            team = team_block.get("team", {}) or {}
            team_id = team.get("id")
            for entry in team_block.get("players", []) or []:
                pl = entry.get("player", {}) or {}
                pname = pl.get("name")
                if not pname:
                    continue
                stats = entry.get("statistics", []) or []
                st = stats[0] if stats else {}
                games = st.get("games", {}) or {}
                goals = st.get("goals", {}) or {}
                shots = st.get("shots", {}) or {}
                fouls = st.get("fouls", {}) or {}
                cards = st.get("cards", {}) or {}
                nkey = name_key(pname)
                if nkey in seen:
                    continue  # two names normalise to the same key — keep the first
                seen.add(nkey)

                row = session.execute(
                    select(PlayerMatchStat).where(
                        PlayerMatchStat.fixture_id == fixture_id,
                        PlayerMatchStat.name_key == nkey,
                    )
                ).scalar_one_or_none()
                if row is None:
                    row = PlayerMatchStat(fixture_id=fixture_id, name_key=nkey)
                    session.add(row)
                row.player_name = pname
                row.team_id = team_id
                row.minutes = to_int(games.get("minutes")) or 0
                row.goals = to_int(goals.get("total")) or 0
                row.assists = to_int(goals.get("assists")) or 0
                row.shots = to_int(shots.get("total")) or 0
                row.shots_on = to_int(shots.get("on")) or 0
                row.fouls_committed = to_int(fouls.get("committed")) or 0
                row.fouls_drawn = to_int(fouls.get("drawn")) or 0
                row.yellow = to_int(cards.get("yellow")) or 0
                row.red = to_int(cards.get("red")) or 0
                written += 1
        session.commit()
        result.rows_written = written
        return written


def _aggregate_wc2026_rates(session: Session) -> int:
    """Roll every stored PlayerMatchStat up into live WC2026 per-90 PlayerRate rows
    (source 'wc2026'). Sums real minutes/events across the tournament so far —
    nothing fabricated; players with zero minutes are skipped."""
    rows = list(session.execute(select(PlayerMatchStat)).scalars())
    agg: dict[str, dict] = {}
    for r in rows:
        if not r.name_key or not r.minutes:
            continue
        a = agg.setdefault(r.name_key, {
            "player_name": r.player_name, "minutes": 0, "matches": 0,
            "goals": 0, "assists": 0, "shots": 0, "shots_on": 0,
            "fouls_committed": 0, "fouls_drawn": 0, "yellow": 0,
        })
        a["player_name"] = a["player_name"] or r.player_name
        a["minutes"] += r.minutes or 0
        a["matches"] += 1
        a["goals"] += r.goals or 0
        a["assists"] += r.assists or 0
        a["shots"] += r.shots or 0
        a["shots_on"] += r.shots_on or 0
        a["fouls_committed"] += r.fouls_committed or 0
        a["fouls_drawn"] += r.fouls_drawn or 0
        a["yellow"] += r.yellow or 0

    written = 0
    for nkey, a in agg.items():
        mins = a["minutes"]
        if not mins:
            continue
        rate = session.execute(
            select(PlayerRate).where(
                PlayerRate.name_key == nkey,
                PlayerRate.source == SOURCE_WC2026,
                PlayerRate.competition == "World Cup",
                PlayerRate.season == "2026",
            )
        ).scalar_one_or_none()
        if rate is None:
            rate = PlayerRate(name_key=nkey, source=SOURCE_WC2026,
                              competition="World Cup", season="2026")
            session.add(rate)
        rate.player_name = a["player_name"]
        rate.player_id = None
        rate.minutes = mins
        rate.matches = a["matches"]
        rate.goals_per90 = per90(a["goals"], mins)
        rate.assists_per90 = per90(a["assists"], mins)
        rate.shots_per90 = per90(a["shots"], mins)
        rate.sot_per90 = per90(a["shots_on"], mins)
        rate.fouls_committed_per90 = per90(a["fouls_committed"], mins)
        rate.fouls_drawn_per90 = per90(a["fouls_drawn"], mins)
        rate.yellow_per90 = per90(a["yellow"], mins)
        written += 1
    session.commit()
    return written


def ingest_wc2026_player_stats(session: Session, *, refresh: bool = False) -> dict:
    """Fetch per-player lines for every finished WC2026 fixture (1 credit each,
    budget-guarded), then aggregate into live 'wc2026' per-90 rates.

    Skips fixtures already ingested unless `refresh=True`. Returns a small report."""
    settings = get_settings()
    finished = list(
        session.execute(
            select(Fixture).where(Fixture.status_short.in_(FINISHED_STATUSES))
        ).scalars()
    )
    already = {
        fid for (fid,) in session.execute(
            select(PlayerMatchStat.fixture_id).distinct()
        )
    }
    fixtures_done = 0
    rows = 0
    for fx in finished:
        if not refresh and fx.id in already:
            continue
        if remaining(session, SOURCE, settings.api_football_daily_budget) < 1:
            break
        try:
            rows += ingest_fixture_players(session, fx.id)
            fixtures_done += 1
        except Exception:  # noqa: BLE001 — one bad fixture shouldn't kill the batch
            session.rollback()
    rated = _aggregate_wc2026_rates(session)
    return {
        "finished_fixtures": len(finished),
        "fixtures_ingested": fixtures_done,
        "player_rows": rows,
        "wc2026_rates": rated,
    }
