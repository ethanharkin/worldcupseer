"""Wire stored rates → prop models. Pure-model code stays in app/models.

Builds PlayerForm / OpponentForm / MatchSetup from the DB for a given source +
competition + season, then runs the models. Returns PropProbability objects (or
insufficient results) — never a fabricated number.
"""

from __future__ import annotations

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Fixture, OddsSnapshot, Player, PlayerRate, TeamRate
from app.models.context import MatchSetup, OpponentForm, PlayerForm
from app.models.corners import TeamCornerForm, match_corners_prop, team_corners_prop
from app.models.discipline import player_card_prop, player_fouls_prop
from app.models.factors import compute_baselines
from app.models.goals import anytime_assist, anytime_goalscorer
from app.models.shots import shots_prop, sot_prop
from app.models.shrinkage import apply_shrinkage, compute_player_baselines
from app.models.value import assess_value, devig_two_way
from app.ingestion.team_aliases import canonical_team_key
from app.ingestion.util import name_key
from app.services.freshness import freshness_for

# Player-prop manual prices are stored as OddsSnapshot rows; the complement (Under/
# No) shares the market+line so we mark it with a suffix on the selection.
PLAYER_UNDER_SUFFIX = " (under)"


def _line_key(line):
    return round(line, 3) if line is not None else None


def _player_staking() -> dict:
    s = get_settings()
    return {
        "kelly_multiplier": s.kelly_fraction,
        "bankroll": s.bankroll if s.bankroll > 0 else None,
        "max_stake": s.max_stake if s.max_stake > 0 else None,
    }


def save_player_prop_price(
    session: Session, *, fixture_id: int, player: str, market: str,
    line: float | None, over_odds: float, under_odds: float | None = None,
) -> None:
    """Persist a hand-entered Paddy Power player-prop price so the board shows its
    edge on reload. Replaces any prior price for the same player/market/line."""
    over_sel, under_sel = player, player + PLAYER_UNDER_SUFFIX
    line_cond = OddsSnapshot.line.is_(None) if line is None else OddsSnapshot.line == line
    session.execute(
        delete(OddsSnapshot).where(
            OddsSnapshot.fixture_id == fixture_id,
            OddsSnapshot.market == market,
            OddsSnapshot.selection.in_([over_sel, under_sel]),
            line_cond,
        )
    )
    session.add(OddsSnapshot(
        fixture_id=fixture_id, bookmaker="paddypower", market=market,
        selection=over_sel, line=line, price_decimal=over_odds,
        is_manual=True, source="manual",
    ))
    if under_odds:
        session.add(OddsSnapshot(
            fixture_id=fixture_id, bookmaker="paddypower", market=market,
            selection=under_sel, line=line, price_decimal=under_odds,
            is_manual=True, source="manual",
        ))
    session.commit()


def clear_player_prop_price(
    session: Session, *, fixture_id: int, player: str, market: str, line: float | None
) -> None:
    line_cond = OddsSnapshot.line.is_(None) if line is None else OddsSnapshot.line == line
    session.execute(
        delete(OddsSnapshot).where(
            OddsSnapshot.fixture_id == fixture_id,
            OddsSnapshot.market == market,
            OddsSnapshot.selection.in_([player, player + PLAYER_UNDER_SUFFIX]),
            line_cond,
        )
    )
    session.commit()


def _player_prop_prices(session: Session, fixture_id: int) -> dict:
    """Lookup of saved manual prices for a fixture, keyed (market, player, line) ->
    {'over': float, 'under': float|None}. Keeps the latest price per selection."""
    rows = list(
        session.execute(
            select(OddsSnapshot).where(
                OddsSnapshot.fixture_id == fixture_id, OddsSnapshot.is_manual.is_(True)
            )
        ).scalars()
    )
    latest: dict[tuple, OddsSnapshot] = {}
    for r in rows:
        k = (r.market, r.selection, _line_key(r.line))
        cur = latest.get(k)
        if cur is None or r.fetched_at >= cur.fetched_at:
            latest[k] = r
    out: dict[tuple, dict] = {}
    for r in latest.values():
        sel, side = r.selection, "over"
        if sel.endswith(PLAYER_UNDER_SUFFIX):
            sel, side = sel[: -len(PLAYER_UNDER_SUFFIX)], "under"
        out.setdefault((r.market, sel, _line_key(r.line)), {})[side] = r.price_decimal
    return out


def _saved_value(prop, saved: dict) -> dict | None:
    """Assess a prop against a saved price — the same numbers the inline editor
    produces, so a reloaded board shows the identical edge."""
    over = saved.get("over")
    if over is None:
        return None
    under = saved.get("under")
    fair = overround = None
    if under:
        fair, _u, overround = devig_two_way(over, under)
    a = assess_value(
        market=prop.market, selection=prop.selection,
        model_probability=prop.probability, decimal_odds=over,
        bookmaker="paddypower", line=prop.line, fair_probability=fair,
        overround=overround, confidence=prop.confidence, **_player_staking(),
    )
    return {
        "over_odds": over, "under_odds": under, "edge": a.edge,
        "ev_per_unit": a.ev_per_unit, "is_value": a.is_value,
        "fair_probability": a.fair_probability, "devigged": a.devigged,
        "suggested_stake": a.suggested_stake,
    }

# Player-rate source preference: live WC2026 form (the most direct evidence) over
# fresh club-season form (FBref) over qualifier/season stats over the WC2022 floor.
_PLAYER_SOURCE_RANK = {"wc2026": 4, "fbref": 3, "api-football": 2, "statsbomb": 1}
# WC2026 is the most relevant form, but one match is too thin to discard a full
# club/qualifier history. Require ~a match's worth of minutes before WC2026 form
# overrides the broader base; below that it falls back (and small-sample WC2026 is
# still stabilised by shrinkage + flagged by the confidence band).
_WC2026_MIN_MINUTES = 90
# Team-rate source preference for opponent merging (form goals, statsbomb fouls/corners).
_TEAM_SOURCE_RANK = {"api-football-form": 3, "api-football": 2, "statsbomb": 1}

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
    player_name_key: str | None = None,
    player_rate: PlayerRate | None = None,
    source: str | None = None,
    competition: str | None = None,
    season: str | None = None,
    opponent_team_key: str | None = None,
    opponent_form: OpponentForm | None = None,
    expected_minutes: float = 90.0,
    minutes_confirmed: bool = False,
    neutral: bool = True,
) -> list:
    """Run all player-level props for one player vs an optional opponent.

    Either pass `player_rate` directly (the player board resolves the freshest
    source itself), or `player_name_key` + source/competition/season to look it up.
    `opponent_form` overrides the internal opponent lookup so the opponent factor
    can come from a different (e.g. national-team) source than the player rate.
    """
    pr = player_rate or _resolve_player(session, player_name_key, source, competition, season)
    if pr is None:
        return []
    # Use the resolved rate's own context for baselines/shrinkage.
    src, comp, ssn = pr.source, pr.competition, pr.season

    if opponent_form is not None:
        opp = opponent_form
    else:
        opp_rate = None
        if opponent_team_key:
            opp_rate = session.execute(
                select(TeamRate).where(
                    TeamRate.name_key == opponent_team_key,
                    TeamRate.source == src,
                    TeamRate.competition == comp,
                    TeamRate.season == ssn,
                )
            ).scalar_one_or_none()
        opp = _opponent_form(opp_rate)

    baselines = compute_baselines(_team_rates(session, src, comp, ssn))
    player = _player_form(pr)

    # Shrink small-sample rates toward the population baseline (empirical Bayes).
    complete = src in _COMPLETE_SOURCES
    all_player_rates = list(
        session.execute(
            select(PlayerRate).where(
                PlayerRate.source == src,
                PlayerRate.competition == comp,
                PlayerRate.season == ssn,
            )
        ).scalars()
    )
    player_baselines = compute_player_baselines(all_player_rates, complete=complete)
    player = apply_shrinkage(player, player_baselines, complete=complete)

    # xG backfill: the free FBref club tables don't expose xG/xA, so if the chosen
    # rate lacks them, take them from another source for the same player that does
    # (StatsBomb, internationals). Each metric uses its best available source.
    if (player.xg_per90 is None or player.xa_per90 is None) and pr.name_key:
        xg_rows = session.execute(
            select(PlayerRate).where(
                PlayerRate.name_key == pr.name_key,
                PlayerRate.xg_per90.is_not(None),
            )
        ).scalars().all()
        # Prefer the xG-native current source (Understat), then most minutes.
        _xg_rank = {"understat": 2, "statsbomb": 1}
        backfill = max(
            xg_rows,
            key=lambda r: (_xg_rank.get(r.source, 0), r.minutes or 0),
            default=None,
        )
        if backfill:
            if player.xg_per90 is None:
                player.xg_per90 = backfill.xg_per90
            if player.xa_per90 is None:
                player.xa_per90 = backfill.xa_per90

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


def _pick(props: list, market: str, line=None):
    for p in props:
        if p.market == market and (line is None or p.line == line):
            return p
    return None


def _candidate_rates(
    session: Session, name_key_val: str | None, source: str | None = None
) -> list[PlayerRate]:
    """Player rates matching a name — exact name_key first, then all-tokens-contained
    fuzzy (squad names are often 'A. Surname' vs full names in the rate sources).
    Optionally restricted to one source."""
    if not name_key_val:
        return []
    base = select(PlayerRate)
    if source:
        base = base.where(PlayerRate.source == source)
    rows = session.execute(
        base.where(PlayerRate.name_key == name_key_val)
    ).scalars().all()
    if rows:
        return rows
    tokens = [t for t in name_key_val.split() if len(t) > 1]
    if not tokens:
        return []
    stmt = base
    for t in tokens:
        stmt = stmt.where(PlayerRate.name_key.like(f"%{t}%"))
    return session.execute(stmt).scalars().all()


def best_player_rate(session: Session, name_key_val: str | None) -> PlayerRate | None:
    """Best player rate across sources. WC2026 live form wins once it has a credible
    sample (most direct evidence); otherwise the freshest source with the most
    minutes and tightest name match."""
    rows = _candidate_rates(session, name_key_val)
    if not rows:
        return None

    def rank(r: PlayerRate):
        return (
            _PLAYER_SOURCE_RANK.get(r.source, 0),
            r.minutes or 0,
            -len((r.name_key or "").split()),
        )

    # Prefer live WC2026 form once it clears the minimum sample; a thinner WC2026
    # line shouldn't beat a full club/qualifier history, so exclude it from the
    # fallback pool rather than letting its source rank win on too little data.
    wc_ok = [
        r for r in rows
        if r.source == "wc2026" and (r.minutes or 0) >= _WC2026_MIN_MINUTES
    ]
    if wc_ok:
        return max(wc_ok, key=rank)
    pool = [r for r in rows if r.source != "wc2026"] or rows
    return max(pool, key=rank)


def expected_national_minutes(
    session: Session, name_key_val: str | None, default: float = 90.0
) -> tuple[float, str]:
    """Estimate a player's expected minutes for a national-team match from their
    actual national role (avg minutes/appearance in WC qualifiers/finals), NOT their
    club minutes — a club squad player can be a national starter and vice versa.

    Returns (minutes, basis). Falls back to `default` (assume starts) with a note
    when no national appearance data exists.
    """
    if not name_key_val:
        return default, "assumed full match (no national appearance data)"
    rows = [
        r for r in _candidate_rates(session, name_key_val, source="api-football")
        if (r.matches or 0) > 0 and r.minutes is not None
    ]
    if not rows:
        return default, "assumed full match (no national appearance data)"
    r = max(rows, key=lambda x: x.matches or 0)
    mpm = min(90.0, (r.minutes or 0) / (r.matches or 1))
    return round(mpm, 1), f"~{mpm:.0f} min/national appearance ({r.matches} apps, {r.competition})"


def _merged_opponent_form(
    session: Session, team_id: int | None, team_name: str | None
) -> OpponentForm | None:
    """Build an opponent profile by taking each metric from the best source that
    has it (goals from fresh form; fouls/corners from StatsBomb, which carries them)."""
    keys = {canonical_team_key(team_name), name_key(team_name)} - {None}
    conds = []
    if team_id is not None:
        conds.append(TeamRate.team_id == team_id)
    if keys:
        conds.append(TeamRate.name_key.in_(keys))
    if not conds:
        return None
    rows = session.execute(select(TeamRate).where(or_(*conds))).scalars().all()
    if not rows:
        return None
    rows.sort(key=lambda r: _TEAM_SOURCE_RANK.get(r.source, 0), reverse=True)

    def pick(attr: str):
        for r in rows:
            v = getattr(r, attr, None)
            if v is not None:
                return v
        return None

    return OpponentForm(
        shots_against_per90=pick("shots_against_per90"),
        goals_against_per90=pick("goals_against_per90"),
        xg_against_per90=pick("xg_against_per90"),
        corners_against_per90=pick("corners_against_per90"),
        fouls_against_per90=pick("fouls_against_per90"),
        yellow_against_per90=pick("yellow_against_per90"),
        corners_for_per90=pick("corners_for_per90"),
        fouls_for_per90=pick("fouls_for_per90"),
        goals_for_per90=pick("goals_for_per90"),
        xg_for_per90=pick("xg_for_per90"),
        shots_for_per90=pick("shots_for_per90"),
    )


def fixture_player_props(
    session: Session,
    fixture_id: int,
    *,
    source: str = "statsbomb",
    competition: str = "International - FIFA World Cup",
    season: str = "2022",
    expected_minutes: float = 90.0,
) -> dict | None:
    """For both teams' squads, return players ranked by anytime-scorer, fouls and
    card probability for this fixture (opponent-adjusted). Players without rate
    data are omitted (no guessing). Needs squads ingested (cli.py squads)."""
    fx = session.get(Fixture, fixture_id)
    if fx is None or fx.home_team is None or fx.away_team is None:
        return None

    prices = _player_prop_prices(session, fixture_id)

    def board_for(team, opponent_team) -> dict:
        players = session.execute(
            select(Player).where(Player.team_id == team.id)
        ).scalars().all()
        opp_form = _merged_opponent_form(session, opponent_team.id, opponent_team.name)
        # One ranked list per surfaced market. The player models also produce
        # shots/SoT/assists, not just scorer/fouls/cards — surface them all so the
        # board prices every market the model can.
        keys = ("scorers", "assists", "shots", "sot", "foulers", "cards")
        lists: dict[str, list] = {k: [] for k in keys}
        for pl in players:
            if not pl.name_key:
                continue
            pr = best_player_rate(session, pl.name_key)
            if pr is None:
                continue
            # Expected minutes from the player's NATIONAL role (qualifier/finals
            # appearances), not their club minutes — a club squad player can be a
            # national starter and vice versa.
            em, em_basis = expected_national_minutes(session, pl.name_key,
                                                     default=expected_minutes)
            props = player_props(
                session, player_rate=pr, opponent_form=opp_form, expected_minutes=em,
            )
            if not props:
                continue
            base = {"player": pl.name, "position": pl.position,
                    "exp_minutes": em, "minutes_basis": em_basis}

            def add(key: str, prop) -> None:
                if prop and not prop.insufficient and prop.probability is not None:
                    entry = {
                        **base, "line": prop.line,
                        "probability": prop.probability, "confidence": prop.confidence,
                    }
                    saved = prices.get((prop.market, pl.name, _line_key(prop.line)))
                    if saved:
                        entry["saved"] = _saved_value(prop, saved)
                    lists[key].append(entry)

            add("scorers", _pick(props, "anytime_goalscorer"))
            add("assists", _pick(props, "anytime_assist"))
            add("shots", _pick(props, "shots", 1.5))
            add("sot", _pick(props, "shots_on_target", 0.5))
            add("foulers", _pick(props, "player_fouls", 1.5))
            add("cards", _pick(props, "player_card"))
        for k in keys:
            lists[k].sort(key=lambda x: x["probability"], reverse=True)
        return {"team": team.name, **lists}

    return {
        "fixture_id": fixture_id,
        "source_note": "rates: live WC2026 form first (most direct), then FBref "
                       "club, Understat xG, WC qualifiers, StatsBomb; expected "
                       "minutes from national role; opponent merged across sources",
        "home": board_for(fx.home_team, fx.away_team),
        "away": board_for(fx.away_team, fx.home_team),
    }
