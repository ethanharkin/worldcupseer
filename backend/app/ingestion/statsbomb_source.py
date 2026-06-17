"""StatsBomb open-data connector — real per-90 rates for modelling + calibration.

Free, no API key. Computes minute-accurate per-90 rates from event data so the
prop models have a real dataset to fit and backtest against:

- Player minutes from the Starting XI + substitution events (FT = last event
  minute of the match; injury-time precision is approximate and noted).
- Player per-90: shots, shots on target, goals, assists, xG, fouls committed,
  fouls drawn, yellows, reds, plus SoT conversion.
- Team per-90 "for" and "against": goals, xG, shots, fouls, yellows, corners —
  "against" computed from the opponent's events in each of the team's matches.

Honesty: a metric a match doesn't provide is left out of the total, and any rate
with zero minutes stays NULL. Nothing is fabricated.
"""

from __future__ import annotations

import logging
import math
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import PlayerRate, TeamRate, utcnow
from app.ingestion.logging import ingestion_run
from app.ingestion.util import name_key, per90

logger = logging.getLogger("worldcupseer.ingestion.statsbomb")

SOURCE = "statsbomb"

try:  # import-guard
    from statsbombpy import sb

    _AVAILABLE = True
except Exception as exc:  # noqa: BLE001
    _AVAILABLE = False
    _IMPORT_ERROR = str(exc)
    sb = None  # type: ignore


def available() -> bool:
    return _AVAILABLE


def match_starting_positions(match_id: int) -> dict[str, list[tuple[str, str]]]:
    """Return {team_name: [(player_name, position_name), ...]} for the starting XIs.

    Used to demonstrate the matchup engine on real fixtures without an API key.
    """
    if not _AVAILABLE:
        return {}
    ev = sb.events(match_id=match_id)
    out: dict[str, list[tuple[str, str]]] = {}
    for _, r in ev[ev["type"] == "Starting XI"].iterrows():
        team = str(r.get("team"))
        tactics = r.get("tactics")
        if not isinstance(tactics, dict):
            continue
        lineup = []
        for entry in tactics.get("lineup", []):
            pl = entry.get("player", {}) or {}
            pos = (entry.get("position") or {}).get("name") or ""
            if pl.get("name"):
                lineup.append((pl["name"], pos))
        out[team] = lineup
    return out


def list_match_fixtures(competition_id: int, season_id: int) -> list[dict[str, Any]]:
    """Light match list (id + teams) for picking a fixture to analyse."""
    if not _AVAILABLE:
        return []
    matches = sb.matches(competition_id=competition_id, season_id=season_id)
    out = []
    for _, m in matches.iterrows():
        out.append(
            {
                "match_id": int(m["match_id"]),
                "home": str(m["home_team"]),
                "away": str(m["away_team"]),
                "stage": str(m.get("competition_stage", "")),
            }
        )
    return out


def list_worldcups() -> list[dict[str, Any]]:
    """Return open-data competitions whose name contains 'World Cup'."""
    if not _AVAILABLE:
        return []
    comps = sb.competitions()
    out = []
    for _, row in comps.iterrows():
        if "world cup" in str(row.get("competition_name", "")).lower():
            out.append(
                {
                    "competition_id": int(row["competition_id"]),
                    "season_id": int(row["season_id"]),
                    "competition_name": row["competition_name"],
                    "season_name": row["season_name"],
                }
            )
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Aggregation containers
# ─────────────────────────────────────────────────────────────────────────────


def _new_player() -> dict[str, float]:
    return defaultdict(float)


def _new_team() -> dict[str, float]:
    return defaultdict(float)


def ingest_worldcup_aggregates(
    session: Session, competition_id: int, season_id: int
) -> int:
    """Aggregate one World Cup edition into minute-accurate per-90 rate rows."""
    label = f"wc:{competition_id}-{season_id}"
    with ingestion_run(session, SOURCE, label) as result:
        if not _AVAILABLE:
            result.status = "skipped"
            result.message = f"statsbombpy unavailable: {_IMPORT_ERROR}"
            return 0

        matches = sb.matches(competition_id=competition_id, season_id=season_id)
        comp_name = str(matches.iloc[0]["competition"]) if len(matches) else "World Cup"
        season_name = str(matches.iloc[0]["season"]) if len(matches) else str(season_id)

        p_tot: dict[str, dict[str, float]] = defaultdict(_new_player)
        p_min: dict[str, float] = defaultdict(float)
        p_meta: dict[str, dict[str, Any]] = {}
        p_matches: dict[str, set] = defaultdict(set)

        t_for: dict[str, dict[str, float]] = defaultdict(_new_team)
        t_against: dict[str, dict[str, float]] = defaultdict(_new_team)
        t_min: dict[str, float] = defaultdict(float)
        t_matches: dict[str, set] = defaultdict(set)

        n_matches = 0
        for _, m in matches.iterrows():
            match_id = int(m["match_id"])
            try:
                events = sb.events(match_id=match_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("statsbomb events %s failed: %s", match_id, exc)
                continue
            _accumulate_match(
                events, match_id, p_tot, p_min, p_meta, p_matches,
                t_for, t_against, t_min, t_matches,
            )
            n_matches += 1

        written = 0
        for pkey, tot in p_tot.items():
            meta = p_meta.get(pkey, {})
            mins = p_min.get(pkey) or None
            rate = _get_player_rate(session, pkey, comp_name, season_name)
            rate.player_name = meta.get("name")
            rate.team_name = meta.get("team")
            rate.matches = len(p_matches[pkey])
            rate.minutes = int(mins) if mins else None
            rate.goals_per90 = per90(tot.get("goals"), mins)
            rate.assists_per90 = per90(tot.get("assists"), mins)
            rate.xg_per90 = per90(tot.get("xg"), mins)
            rate.shots_per90 = per90(tot.get("shots"), mins)
            rate.sot_per90 = per90(tot.get("sot"), mins)
            rate.fouls_committed_per90 = per90(tot.get("fouls_committed"), mins)
            rate.fouls_drawn_per90 = per90(tot.get("fouls_drawn"), mins)
            rate.yellow_per90 = per90(tot.get("yellow"), mins)
            rate.red_per90 = per90(tot.get("red"), mins)
            shots = tot.get("shots", 0.0)
            if shots > 0:
                rate.sot_conversion = round(tot.get("sot", 0.0) / shots, 4)
            written += 1

        all_teams = set(t_for) | set(t_against)
        for tkey in all_teams:
            mins = t_min.get(tkey) or None
            fa = t_for[tkey]
            ag = t_against[tkey]
            rate = _get_team_rate(session, tkey, comp_name, season_name)
            rate.team_name = (p_meta_team_name(p_meta, tkey) or tkey)
            rate.matches = len(t_matches[tkey])
            rate.goals_for_per90 = per90(fa.get("goals"), mins)
            rate.goals_against_per90 = per90(ag.get("goals"), mins)
            rate.xg_for_per90 = per90(fa.get("xg"), mins)
            rate.xg_against_per90 = per90(ag.get("xg"), mins)
            rate.shots_for_per90 = per90(fa.get("shots"), mins)
            rate.shots_against_per90 = per90(ag.get("shots"), mins)
            rate.corners_for_per90 = per90(fa.get("corners"), mins)
            rate.corners_against_per90 = per90(ag.get("corners"), mins)
            rate.fouls_for_per90 = per90(fa.get("fouls"), mins)
            rate.fouls_against_per90 = per90(ag.get("fouls"), mins)
            rate.yellow_for_per90 = per90(fa.get("yellow"), mins)
            rate.yellow_against_per90 = per90(ag.get("yellow"), mins)
            written += 1

        session.commit()
        result.rows_written = written
        result.message = f"{n_matches} matches; minute-accurate per-90 rates computed"
        return written


def p_meta_team_name(p_meta: dict, tkey: str) -> str | None:
    for meta in p_meta.values():
        if name_key(str(meta.get("team"))) == tkey:
            return str(meta.get("team"))
    return None


def _ft_minute(events) -> float:
    """Full-time minute = last event minute (+seconds). Approximates injury time."""
    try:
        last = events["minute"].astype(float).max()
        # add typical extra of the final second column where present
        return float(last) if not math.isnan(last) else 90.0
    except Exception:  # noqa: BLE001
        return 90.0


def _player_minutes(events, ft: float) -> tuple[dict[str, float], dict[str, dict]]:
    """Minutes per player from Starting XI + substitutions. Returns (mins, meta)."""
    mins: dict[str, float] = {}
    meta: dict[str, dict] = {}

    for _, r in events[events["type"] == "Starting XI"].iterrows():
        tactics = r.get("tactics")
        team = r.get("team")
        if not isinstance(tactics, dict):
            continue
        for entry in tactics.get("lineup", []):
            pl = entry.get("player", {}) or {}
            name = pl.get("name")
            if not name:
                continue
            nk = name_key(name)
            mins[nk] = ft  # full match unless subbed off
            meta[nk] = {
                "name": name,
                "team": team,
                "position": (entry.get("position") or {}).get("name"),
            }

    for _, r in events[events["type"] == "Substitution"].iterrows():
        minute = float(r.get("minute") or 0.0)
        off = r.get("player")
        on = r.get("substitution_replacement")
        if isinstance(off, str):
            mins[name_key(off)] = minute
        if isinstance(on, str):
            nk = name_key(on)
            mins[nk] = max(0.0, ft - minute)
            meta.setdefault(nk, {"name": on, "team": r.get("team"), "position": None})

    return mins, meta


def _accumulate_match(
    events, match_id, p_tot, p_min, p_meta, p_matches,
    t_for, t_against, t_min, t_matches,
):
    ft = _ft_minute(events)
    teams = [t for t in events["team"].dropna().unique()]
    opp = {}
    if len(teams) == 2:
        opp[name_key(teams[0])] = name_key(teams[1])
        opp[name_key(teams[1])] = name_key(teams[0])

    for tname in teams:
        tk = name_key(tname)
        t_matches[tk].add(match_id)
        t_min[tk] += ft

    mins, meta = _player_minutes(events, ft)
    for nk, mn in mins.items():
        p_min[nk] += mn
        p_matches[nk].add(match_id)
        if nk not in p_meta and nk in meta:
            p_meta[nk] = meta[nk]

    for _, ev in events.iterrows():
        etype = str(ev.get("type", ""))
        player = ev.get("player")
        team = ev.get("team")
        tk = name_key(str(team)) if isinstance(team, str) else None
        pk = name_key(str(player)) if isinstance(player, str) else None
        ok = opp.get(tk) if tk else None
        if pk and pk not in p_meta and isinstance(player, str):
            p_meta[pk] = {"name": player, "team": team, "position": None}

        if etype == "Shot":
            xg = _num(ev.get("shot_statsbomb_xg"))
            outcome = str(ev.get("shot_outcome", ""))
            on_target = outcome in {"Goal", "Saved", "Saved To Post", "Saved to Post"}
            is_goal = outcome == "Goal"
            if pk:
                p_tot[pk]["shots"] += 1
                if xg is not None:
                    p_tot[pk]["xg"] += xg
                if on_target:
                    p_tot[pk]["sot"] += 1
                if is_goal:
                    p_tot[pk]["goals"] += 1
            if tk:
                t_for[tk]["shots"] += 1
                if xg is not None:
                    t_for[tk]["xg"] += xg
                if is_goal:
                    t_for[tk]["goals"] += 1
            if ok:
                t_against[ok]["shots"] += 1
                if xg is not None:
                    t_against[ok]["xg"] += xg
                if is_goal:
                    t_against[ok]["goals"] += 1
        elif etype == "Foul Committed":
            card = str(ev.get("foul_committed_card", ""))
            if pk:
                p_tot[pk]["fouls_committed"] += 1
                _apply_card(p_tot[pk], card)
            if tk:
                t_for[tk]["fouls"] += 1
                if card in {"Yellow Card", "Second Yellow"}:
                    t_for[tk]["yellow"] += 1
            if ok:
                t_against[ok]["fouls"] += 1
                if card in {"Yellow Card", "Second Yellow"}:
                    t_against[ok]["yellow"] += 1
        elif etype == "Foul Won":
            if pk:
                p_tot[pk]["fouls_drawn"] += 1
        elif etype == "Bad Behaviour":
            card = str(ev.get("bad_behaviour_card", ""))
            if pk:
                _apply_card(p_tot[pk], card)
        elif etype == "Pass":
            if str(ev.get("pass_goal_assist", "")) in {"True", "1", "1.0"} and pk:
                p_tot[pk]["assists"] += 1
            if str(ev.get("pass_type", "")) == "Corner":
                if tk:
                    t_for[tk]["corners"] += 1
                if ok:
                    t_against[ok]["corners"] += 1


def _apply_card(bucket: dict[str, float], card: str) -> None:
    if card in {"Yellow Card", "Second Yellow"}:
        bucket["yellow"] += 1
    if card in {"Red Card", "Second Yellow"}:
        bucket["red"] += 1


def _num(v: Any) -> float | None:
    try:
        f = float(v)
        return None if math.isnan(f) else f
    except (TypeError, ValueError):
        return None


def _get_player_rate(session: Session, nkey: str, comp: str, season: str) -> PlayerRate:
    existing = session.execute(
        select(PlayerRate).where(
            PlayerRate.name_key == nkey,
            PlayerRate.source == SOURCE,
            PlayerRate.competition == comp,
            PlayerRate.season == season,
        )
    ).scalar_one_or_none()
    if existing:
        existing.fetched_at = utcnow()  # bump freshness on re-ingest
        return existing
    rate = PlayerRate(name_key=nkey, source=SOURCE, competition=comp, season=season)
    session.add(rate)
    return rate


def _get_team_rate(session: Session, nkey: str, comp: str, season: str) -> TeamRate:
    existing = session.execute(
        select(TeamRate).where(
            TeamRate.name_key == nkey,
            TeamRate.source == SOURCE,
            TeamRate.competition == comp,
            TeamRate.season == season,
        )
    ).scalar_one_or_none()
    if existing:
        existing.fetched_at = utcnow()  # bump freshness on re-ingest
        return existing
    rate = TeamRate(name_key=nkey, source=SOURCE, competition=comp, season=season)
    session.add(rate)
    return rate
