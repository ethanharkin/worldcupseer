"""FBref / Understat ingestion via the `soccerdata` library — the rate engine.

These per-90 rates (xG, xA, shots, fouls committed/drawn, cards, possession,
corners) are what the prop models in Phase 2 actually consume. We pull club-season
data: a World Cup player's club form is the best available baseline for their
underlying rates, applied to the national-team match in the modelling layer.

Robustness notes:
- `soccerdata` is import-guarded: if it can't load (e.g. on a very new Python),
  the rest of the app still runs and these functions report 'skipped'.
- FBref's MultiIndex column layout shifts between versions, so we locate stats by
  keyword search over flattened column names rather than hard-coded paths. A stat
  we cannot locate is stored as NULL — never fabricated as zero.
- FBref enforces ~10 requests/minute; soccerdata caches to disk, so re-runs are
  cheap. We schedule these daily, never per page load.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Player, PlayerRate, Team, TeamRate, utcnow
from app.ingestion.logging import ingestion_run
from app.ingestion.util import name_key, per90, to_float, to_int

logger = logging.getLogger("worldcupseer.ingestion.soccerdata")

SOURCE_FBREF = "fbref"
SOURCE_UNDERSTAT = "understat"

try:  # import-guard: soccerdata pulls heavy deps and may lag new Python versions
    import pandas as pd
    import soccerdata as sd

    _AVAILABLE = True
except Exception as exc:  # noqa: BLE001
    _AVAILABLE = False
    _IMPORT_ERROR = str(exc)
    pd = None  # type: ignore
    sd = None  # type: ignore


def available() -> bool:
    return _AVAILABLE


def _flatten_columns(df: "pd.DataFrame") -> "pd.DataFrame":
    """Join MultiIndex column tuples into single lowercase '_'-separated names."""
    df = df.copy()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [
            "_".join(str(p) for p in tup if str(p) and "unnamed" not in str(p).lower())
            for tup in df.columns
        ]
    else:
        df.columns = [str(c) for c in df.columns]
    df.columns = [c.lower().strip() for c in df.columns]
    return df


def _find(row: "pd.Series", *keyword_groups: tuple[str, ...]) -> Any:
    """Return the value of the first column matching ALL keywords in any group.

    Each group is a tuple of substrings that must all appear in the column name.
    Returns None if nothing matches — the caller treats that as missing data.
    """
    cols = list(row.index)
    for group in keyword_groups:
        for col in cols:
            if all(k in col for k in group):
                return row[col]
    return None


def _link_player(session: Session, nkey: str | None) -> int | None:
    if not nkey:
        return None
    pid = session.execute(
        select(Player.id).where(Player.name_key == nkey)
    ).scalar_one_or_none()
    return pid


def _link_team(session: Session, nkey: str | None) -> int | None:
    if not nkey:
        return None
    return session.execute(
        select(Team.id).where(Team.name_key == nkey)
    ).scalar_one_or_none()


def ingest_fbref_player_rates(
    session: Session, leagues: list[str] | str, seasons: list[str] | str
) -> int:
    """Pull FBref player season rates (standard + shooting + misc + passing).

    Combines stat types on player name so a single PlayerRate row carries goals,
    shots, fouls, cards and key passes. Returns rows written.
    """
    with ingestion_run(session, SOURCE_FBREF, "player_season_stats") as result:
        if not _AVAILABLE:
            result.status = "skipped"
            result.message = f"soccerdata unavailable: {_IMPORT_ERROR}"
            return 0

        fbref = sd.FBref(leagues=leagues, seasons=seasons)
        frames: dict[str, pd.DataFrame] = {}
        for stat_type in ("standard", "shooting", "misc", "passing"):
            try:
                df = _flatten_columns(
                    fbref.read_player_season_stats(stat_type=stat_type).reset_index()
                )
                if "player" in df.columns:
                    # Precompute the normalised name key ONCE (not per-player-per-row).
                    df["_nk"] = df["player"].map(lambda x: name_key(str(x)))
                    df["_season"] = df["season"].astype(str) if "season" in df.columns else ""
                frames[stat_type] = df
            except Exception as exc:  # noqa: BLE001 — one stat type failing isn't fatal
                logger.warning("FBref %s failed: %s", stat_type, exc)

        if "standard" not in frames:
            result.status = "partial"
            result.message = "FBref standard stats unavailable; no rates written"
            return 0

        # Index the secondary stat frames by (name_key, season) for O(1) merge.
        indexes: dict[str, dict] = {}
        for st, df in frames.items():
            if st == "standard" or "_nk" not in df.columns:
                continue
            d: dict[tuple, dict] = {}
            for rec in df.to_dict("records"):
                key = (rec.get("_nk"), rec.get("_season", ""))
                if key[0]:
                    d.setdefault(key, rec)
            indexes[st] = d

        written = 0
        for srec in frames["standard"].to_dict("records"):
            pname = srec.get("player")
            if not pname:
                continue
            nkey = srec.get("_nk")
            season = srec.get("_season", "")
            team_name = srec.get("team") or srec.get("squad")

            merged_d = dict(srec)
            for idx in indexes.values():
                r = idx.get((nkey, season))
                if r:
                    merged_d.update(r)
            merged = pd.Series(merged_d)
            srow = merged

            minutes = to_int(_find(srow, ("min",), ("playing", "min")))
            matches = to_int(_find(srow, ("mp",), ("playing", "mp"), ("matches",)))

            rate = _get_or_make_player_rate(session, nkey, SOURCE_FBREF,
                                            comp=str(leagues), season=season)
            # Board matches by name_key; skip the per-player id lookup for speed.
            rate.player_name = str(pname)
            rate.team_name = str(team_name) if team_name is not None else None
            rate.matches = matches
            rate.minutes = minutes

            goals = to_float(_find(merged, ("performance", "gls"), ("gls",), ("goals",)))
            assists = to_float(_find(merged, ("performance", "ast"), ("ast",)))
            xg = to_float(_find(merged, ("expected", "xg"), ("npxg",), ("xg",)))
            xa = to_float(_find(merged, ("expected", "xag"), ("xag",), ("xa",)))
            shots = to_float(_find(merged, ("standard", "sh"), ("_sh",), ("shots",)))
            sot = to_float(_find(merged, ("standard", "sot"), ("sot",)))
            kp = to_float(_find(merged, ("kp",), ("key", "pass")))
            fouls_comm = to_float(_find(merged, ("performance", "fls"), ("fls",)))
            fouls_drawn = to_float(_find(merged, ("performance", "fld"), ("fld",)))
            yellows = to_float(_find(merged, ("performance", "crdy"), ("crdy",)))
            reds = to_float(_find(merged, ("performance", "crdr"), ("crdr",)))

            # Prefer FBref's own per-90 columns; else derive from totals + minutes.
            rate.goals_per90 = _rate_or_per90(merged, ("gls",), goals, minutes)
            rate.assists_per90 = _rate_or_per90(merged, ("ast",), assists, minutes)
            rate.xg_per90 = _rate_or_per90(merged, ("xg",), xg, minutes)
            rate.xa_per90 = _rate_or_per90(merged, ("xag",), xa, minutes)
            rate.shots_per90 = _rate_or_per90(merged, ("sh", "90"), shots, minutes)
            rate.sot_per90 = _rate_or_per90(merged, ("sot", "90"), sot, minutes)
            rate.key_passes_per90 = per90(kp, minutes)
            rate.fouls_committed_per90 = per90(fouls_comm, minutes)
            rate.fouls_drawn_per90 = per90(fouls_drawn, minutes)
            rate.yellow_per90 = per90(yellows, minutes)
            rate.red_per90 = per90(reds, minutes)
            if shots and sot is not None and shots > 0:
                rate.sot_conversion = round(sot / shots, 4)
            written += 1

        session.commit()
        result.rows_written = written
        return written


def _merge_player_row(frames: dict, nkey: str | None, season: str) -> "pd.Series":
    """Build one combined Series across stat-type frames for a player/season."""
    combined: dict[str, Any] = {}
    for df in frames.values():
        if "player" not in df.columns:
            continue
        mask = df["player"].map(lambda x: name_key(str(x)) == nkey)
        if "season" in df.columns:
            mask = mask & (df["season"].astype(str) == season)
        sub = df[mask]
        if len(sub):
            combined.update(sub.iloc[0].to_dict())
    return pd.Series(combined)


def _rate_or_per90(row: "pd.Series", per90_keys: tuple[str, ...],
                   total: Any, minutes: Any) -> float | None:
    """Use FBref's published per-90 if present, else derive it; else None."""
    direct = None
    for col in row.index:
        if all(k in col for k in per90_keys) and "90" in col:
            direct = to_float(row[col])
            if direct is not None:
                return direct
    return per90(total, minutes)


def _get_or_make_player_rate(session: Session, nkey: str | None, source: str,
                             comp: str, season: str) -> PlayerRate:
    existing = session.execute(
        select(PlayerRate).where(
            PlayerRate.name_key == nkey,
            PlayerRate.source == source,
            PlayerRate.competition == comp,
            PlayerRate.season == season,
        )
    ).scalar_one_or_none()
    if existing:
        existing.fetched_at = utcnow()  # bump freshness on re-ingest
        return existing
    rate = PlayerRate(name_key=nkey, source=source, competition=comp, season=season)
    session.add(rate)
    return rate


def ingest_fbref_team_rates(
    session: Session, leagues: list[str] | str, seasons: list[str] | str
) -> int:
    """Pull FBref team season rates incl. possession, shots, fouls, cards, corners."""
    with ingestion_run(session, SOURCE_FBREF, "team_season_stats") as result:
        if not _AVAILABLE:
            result.status = "skipped"
            result.message = f"soccerdata unavailable: {_IMPORT_ERROR}"
            return 0

        fbref = sd.FBref(leagues=leagues, seasons=seasons)
        frames: dict[str, pd.DataFrame] = {}
        for stat_type in ("standard", "shooting", "misc", "possession", "passing_types"):
            try:
                frames[stat_type] = _flatten_columns(
                    fbref.read_team_season_stats(stat_type=stat_type).reset_index()
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("FBref team %s failed: %s", stat_type, exc)

        if "standard" not in frames:
            result.status = "partial"
            result.message = "FBref team standard stats unavailable"
            return 0

        base = frames["standard"]
        written = 0
        for _, srow in base.iterrows():
            tname = _find(srow, ("team",), ("squad",))
            if not tname:
                continue
            nkey = name_key(str(tname))
            season = str(_find(srow, ("season",)) or "")
            merged = _merge_team_row(frames, nkey, season)
            matches = to_int(_find(merged, ("mp",), ("matches",)))
            minutes = to_int(_find(merged, ("min",))) or (matches * 90 if matches else None)

            rate = _get_or_make_team_rate(session, nkey, SOURCE_FBREF,
                                          str(leagues), season)
            rate.team_id = _link_team(session, nkey)
            rate.team_name = str(tname)
            rate.matches = matches
            poss = to_float(_find(merged, ("poss",)))
            rate.possession = round(poss / 100.0, 4) if poss and poss > 1 else poss

            rate.goals_for_per90 = per90(_find(merged, ("performance", "gls"), ("gls",)), minutes)
            rate.xg_for_per90 = per90(_find(merged, ("expected", "xg"), ("xg",)), minutes)
            rate.shots_for_per90 = per90(_find(merged, ("standard", "sh"), ("_sh",)), minutes)
            rate.fouls_for_per90 = per90(_find(merged, ("fls",)), minutes)
            rate.yellow_for_per90 = per90(_find(merged, ("crdy",)), minutes)
            # Corners taken (for). Corners against rarely in season tables -> NULL.
            rate.corners_for_per90 = per90(_find(merged, ("ck",), ("corner",)), minutes)
            written += 1

        session.commit()
        result.rows_written = written
        result.message = "corners_against / against-rates left NULL where source lacks them"
        return written


def _merge_team_row(frames: dict, nkey: str | None, season: str) -> "pd.Series":
    combined: dict[str, Any] = {}
    for df in frames.values():
        team_col = "team" if "team" in df.columns else ("squad" if "squad" in df.columns else None)
        if not team_col:
            continue
        mask = df[team_col].map(lambda x: name_key(str(x)) == nkey)
        if "season" in df.columns:
            mask = mask & (df["season"].astype(str) == season)
        sub = df[mask]
        if len(sub):
            combined.update(sub.iloc[0].to_dict())
    return pd.Series(combined)


def _get_or_make_team_rate(session: Session, nkey: str | None, source: str,
                           comp: str, season: str) -> TeamRate:
    existing = session.execute(
        select(TeamRate).where(
            TeamRate.name_key == nkey,
            TeamRate.source == source,
            TeamRate.competition == comp,
            TeamRate.season == season,
        )
    ).scalar_one_or_none()
    if existing:
        existing.fetched_at = utcnow()  # bump freshness on re-ingest
        return existing
    rate = TeamRate(name_key=nkey, source=source, competition=comp, season=season)
    session.add(rate)
    return rate


SOURCE_UNDERSTAT = "understat"


def ingest_understat_player_rates(
    session: Session, leagues: list[str] | str, seasons: list[str] | str
) -> int:
    """Ingest Understat player season stats — the xG-native source. Stores per-90
    xG, xA, shots, goals, assists, key passes, cards (no fouls — that's FBref's job).
    The board backfills xG/xA from here for current-season players."""
    from sqlalchemy import select as _select

    with ingestion_run(session, SOURCE_UNDERSTAT, "player_season_stats") as result:
        if not _AVAILABLE:
            result.status = "skipped"
            result.message = f"soccerdata unavailable: {_IMPORT_ERROR}"
            return 0

        us = sd.Understat(leagues=leagues, seasons=seasons)
        try:
            df = us.read_player_season_stats().reset_index()
        except Exception as exc:  # noqa: BLE001
            result.status = "partial"
            result.message = f"Understat read failed: {exc}"
            return 0

        written = 0
        for rec in df.to_dict("records"):
            pname = rec.get("player")
            if not pname:
                continue
            nkey = name_key(str(pname))
            season = str(rec.get("season", ""))
            minutes = to_int(rec.get("minutes"))

            existing = session.execute(
                _select(PlayerRate).where(
                    PlayerRate.name_key == nkey,
                    PlayerRate.source == SOURCE_UNDERSTAT,
                    PlayerRate.competition == str(leagues),
                    PlayerRate.season == season,
                )
            ).scalar_one_or_none()
            rate = existing or PlayerRate(
                name_key=nkey, source=SOURCE_UNDERSTAT,
                competition=str(leagues), season=season,
            )
            if existing is None:
                session.add(rate)
            rate.player_name = str(pname)
            rate.team_name = str(rec.get("team")) if rec.get("team") is not None else None
            rate.minutes = minutes
            rate.matches = to_int(rec.get("matches"))
            rate.xg_per90 = per90(rec.get("xg"), minutes)
            rate.xa_per90 = per90(rec.get("xa"), minutes)
            rate.shots_per90 = per90(rec.get("shots"), minutes)
            rate.goals_per90 = per90(rec.get("goals"), minutes)
            rate.assists_per90 = per90(rec.get("assists"), minutes)
            rate.key_passes_per90 = per90(rec.get("key_passes"), minutes)
            rate.yellow_per90 = per90(rec.get("yellow_cards"), minutes)
            shots = to_float(rec.get("shots"))
            written += 1
        session.commit()
        result.rows_written = written
        return written
