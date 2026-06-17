"""Normalised SQLite schema.

Design rules:
- Every ingested record carries `fetched_at` (UTC) and a `source` so the UI can
  show data freshness and provenance, and so we never confuse one feed for another.
- Rates carry `sample_matches` / `sample_minutes` so confidence (sample size) is a
  first-class, queryable property — not an afterthought.
- Nothing here stores a derived probability yet; model outputs land in later phases.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# A fixture is "finished" (score is final, bets/stats can settle) when its
# API-Football short status is full-time, after extra time, or after penalties.
# Defined once so settlement, ingestion and the bracket never drift apart.
FINISHED_STATUSES = ("FT", "AET", "PEN")


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    """Every ingested row records when it was fetched and from where."""

    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="unknown")


# ─────────────────────────────────────────────────────────────────────────────
# Core entities
# ─────────────────────────────────────────────────────────────────────────────


class Team(Base, TimestampMixin):
    __tablename__ = "teams"

    # Primary key is the API-Football team id where available (stable external id).
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    country: Mapped[str | None] = mapped_column(String(80))
    code: Mapped[str | None] = mapped_column(String(10))
    founded: Mapped[int | None] = mapped_column(Integer)
    national: Mapped[bool] = mapped_column(Boolean, default=True)
    logo_url: Mapped[str | None] = mapped_column(String(300))

    players: Mapped[list["Player"]] = relationship(back_populates="team")


class TeamElo(Base, TimestampMixin):
    """World Football Elo rating per national team (eloratings.net).

    A cross-confederation strength anchor: unlike goal rates — which are earned
    against different-strength opponent pools and so aren't directly comparable
    across confederations — Elo places every team on one global scale. Used to
    correct the goal split between two teams in the match model. One current row
    per team, replaced on each refresh; keyed by canonical name for cross-source
    joins. `elo`/`rank` are NULL only when the source omits them (never guessed).
    """

    __tablename__ = "team_elo"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name_key: Mapped[str] = mapped_column(
        String(120), nullable=False, unique=True, index=True
    )
    team_name: Mapped[str] = mapped_column(String(120), nullable=False)
    code: Mapped[str | None] = mapped_column(String(8))
    elo: Mapped[float] = mapped_column(Float, nullable=False)
    rank: Mapped[int | None] = mapped_column(Integer)


class Player(Base, TimestampMixin):
    __tablename__ = "players"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    # Normalised name for fuzzy joins across sources (FBref vs API-Football spelling).
    name_key: Mapped[str | None] = mapped_column(String(160), index=True)
    firstname: Mapped[str | None] = mapped_column(String(120))
    lastname: Mapped[str | None] = mapped_column(String(120))
    nationality: Mapped[str | None] = mapped_column(String(80))
    position: Mapped[str | None] = mapped_column(String(40))
    age: Mapped[int | None] = mapped_column(Integer)
    photo_url: Mapped[str | None] = mapped_column(String(300))

    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), index=True)
    team: Mapped["Team | None"] = relationship(back_populates="players")


class Fixture(Base, TimestampMixin):
    __tablename__ = "fixtures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    league_id: Mapped[int] = mapped_column(Integer, index=True)
    season: Mapped[int] = mapped_column(Integer, index=True)
    round: Mapped[str | None] = mapped_column(String(80))  # e.g. "Group Stage - 1"
    stage: Mapped[str | None] = mapped_column(String(60))  # group / R16 / QF / ...

    kickoff_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    status_short: Mapped[str | None] = mapped_column(String(10))  # NS / 1H / FT ...
    status_long: Mapped[str | None] = mapped_column(String(40))

    venue_name: Mapped[str | None] = mapped_column(String(120))
    venue_city: Mapped[str | None] = mapped_column(String(120))
    # "home" at a World Cup is rare — store neutral flag so models treat venue, not a blanket boost.
    neutral_venue: Mapped[bool] = mapped_column(Boolean, default=True)

    referee: Mapped[str | None] = mapped_column(String(120))

    home_team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), index=True)
    away_team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), index=True)
    home_goals: Mapped[int | None] = mapped_column(Integer)
    away_goals: Mapped[int | None] = mapped_column(Integer)

    home_team: Mapped["Team | None"] = relationship(foreign_keys=[home_team_id])
    away_team: Mapped["Team | None"] = relationship(foreign_keys=[away_team_id])

    lineups: Mapped[list["LineupEntry"]] = relationship(
        back_populates="fixture", cascade="all, delete-orphan"
    )


class LineupEntry(Base, TimestampMixin):
    """One row per player per fixture (starter or bench), with grid position.

    `grid` is API-Football's "row:col" pitch coordinate, the raw material the
    matchup engine (Phase 3) uses to infer positional duels.
    """

    __tablename__ = "lineups"
    __table_args__ = (
        UniqueConstraint("fixture_id", "player_id", name="uq_lineup_fixture_player"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fixture_id: Mapped[int] = mapped_column(ForeignKey("fixtures.id"), index=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), index=True)
    player_id: Mapped[int | None] = mapped_column(ForeignKey("players.id"), index=True)
    player_name: Mapped[str | None] = mapped_column(String(160))

    formation: Mapped[str | None] = mapped_column(String(20))  # e.g. "4-3-3"
    is_starter: Mapped[bool] = mapped_column(Boolean, default=False)
    grid: Mapped[str | None] = mapped_column(String(10))  # "row:col"
    position: Mapped[str | None] = mapped_column(String(10))  # G/D/M/F
    shirt_number: Mapped[int | None] = mapped_column(Integer)
    # Confirmed lineup vs predicted/probable — matters for expected-minutes confidence.
    is_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)

    fixture: Mapped["Fixture"] = relationship(back_populates="lineups")


# ─────────────────────────────────────────────────────────────────────────────
# Rates (the engine of the prop models). Per-90 where applicable.
# ─────────────────────────────────────────────────────────────────────────────


class PlayerRate(Base, TimestampMixin):
    """Per-player rates for one (source, competition, season) context.

    Per-90 columns are nullable: a missing value means "this source didn't supply
    it", which downstream models must read as insufficient data — never as zero.
    """

    __tablename__ = "player_rates"
    __table_args__ = (
        UniqueConstraint(
            "player_id", "source", "competition", "season",
            name="uq_player_rate_context",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int | None] = mapped_column(ForeignKey("players.id"), index=True)
    # Source rows may arrive before we've matched them to an API-Football player id.
    player_name: Mapped[str | None] = mapped_column(String(160), index=True)
    name_key: Mapped[str | None] = mapped_column(String(160), index=True)
    team_name: Mapped[str | None] = mapped_column(String(120))

    competition: Mapped[str] = mapped_column(String(80), default="")
    season: Mapped[str] = mapped_column(String(20), default="")

    # Sample size — drives the confidence indicator.
    matches: Mapped[int | None] = mapped_column(Integer)
    minutes: Mapped[int | None] = mapped_column(Integer)

    # Per-90 rates
    goals_per90: Mapped[float | None] = mapped_column(Float)
    assists_per90: Mapped[float | None] = mapped_column(Float)
    xg_per90: Mapped[float | None] = mapped_column(Float)
    xa_per90: Mapped[float | None] = mapped_column(Float)
    shots_per90: Mapped[float | None] = mapped_column(Float)
    sot_per90: Mapped[float | None] = mapped_column(Float)
    key_passes_per90: Mapped[float | None] = mapped_column(Float)
    fouls_committed_per90: Mapped[float | None] = mapped_column(Float)
    fouls_drawn_per90: Mapped[float | None] = mapped_column(Float)
    yellow_per90: Mapped[float | None] = mapped_column(Float)
    red_per90: Mapped[float | None] = mapped_column(Float)
    # Conversion ratios (kept explicit rather than recomputed downstream).
    sot_conversion: Mapped[float | None] = mapped_column(Float)  # SoT / shots
    penalty_taker: Mapped[bool | None] = mapped_column(Boolean)


class TeamRate(Base, TimestampMixin):
    __tablename__ = "team_rates"
    __table_args__ = (
        UniqueConstraint(
            "team_id", "source", "competition", "season",
            name="uq_team_rate_context",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), index=True)
    team_name: Mapped[str | None] = mapped_column(String(120), index=True)
    name_key: Mapped[str | None] = mapped_column(String(160), index=True)

    competition: Mapped[str] = mapped_column(String(80), default="")
    season: Mapped[str] = mapped_column(String(20), default="")

    matches: Mapped[int | None] = mapped_column(Integer)
    possession: Mapped[float | None] = mapped_column(Float)  # fraction 0..1

    goals_for_per90: Mapped[float | None] = mapped_column(Float)
    goals_against_per90: Mapped[float | None] = mapped_column(Float)
    xg_for_per90: Mapped[float | None] = mapped_column(Float)
    xg_against_per90: Mapped[float | None] = mapped_column(Float)
    shots_for_per90: Mapped[float | None] = mapped_column(Float)
    shots_against_per90: Mapped[float | None] = mapped_column(Float)
    corners_for_per90: Mapped[float | None] = mapped_column(Float)
    corners_against_per90: Mapped[float | None] = mapped_column(Float)
    fouls_for_per90: Mapped[float | None] = mapped_column(Float)
    fouls_against_per90: Mapped[float | None] = mapped_column(Float)
    yellow_for_per90: Mapped[float | None] = mapped_column(Float)
    yellow_against_per90: Mapped[float | None] = mapped_column(Float)


class Referee(Base, TimestampMixin):
    """Referee strictness — feeds the card model (cards per foul / per game)."""

    __tablename__ = "referees"
    __table_args__ = (UniqueConstraint("name_key", "source", name="uq_referee"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    name_key: Mapped[str] = mapped_column(String(160), index=True)
    matches: Mapped[int | None] = mapped_column(Integer)
    fouls_per_game: Mapped[float | None] = mapped_column(Float)
    yellows_per_game: Mapped[float | None] = mapped_column(Float)
    reds_per_game: Mapped[float | None] = mapped_column(Float)
    cards_per_foul: Mapped[float | None] = mapped_column(Float)


# ─────────────────────────────────────────────────────────────────────────────
# Odds + ingestion bookkeeping
# ─────────────────────────────────────────────────────────────────────────────


class OddsSnapshot(Base, TimestampMixin):
    """A single priced selection at a point in time.

    `is_manual` distinguishes Paddy Power prices the user typed in (for player
    props the Odds API doesn't carry) from API-sourced match-market prices.
    De-vigging (Phase 4) groups by (fixture_id, bookmaker, market, line).
    """

    __tablename__ = "odds_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fixture_id: Mapped[int | None] = mapped_column(ForeignKey("fixtures.id"), index=True)
    bookmaker: Mapped[str] = mapped_column(String(60), index=True)
    market: Mapped[str] = mapped_column(String(80), index=True)  # e.g. anytime_goalscorer
    selection: Mapped[str] = mapped_column(String(160))  # player name / Over / Home etc.
    line: Mapped[float | None] = mapped_column(Float)  # e.g. 2.5 for over/under
    price_decimal: Mapped[float] = mapped_column(Float, nullable=False)
    is_manual: Mapped[bool] = mapped_column(Boolean, default=False)


class IngestionLog(Base):
    """Audit trail of every ingestion run — successes, gaps, rate-limit stops."""

    __tablename__ = "ingestion_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    source: Mapped[str] = mapped_column(String(40), index=True)
    endpoint: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(20))  # ok / partial / skipped / error
    rows_written: Mapped[int] = mapped_column(Integer, default=0)
    requests_used: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str | None] = mapped_column(Text)


class LlmCache(Base):
    """Cache of LLM language outputs so we don't pay to regenerate on page load.

    Keyed by a hash of (model, system, user prompt). Stores the prompt for audit —
    so we can always verify the model was given real numbers and asked to write
    around them, never to invent them.
    """

    __tablename__ = "llm_cache"
    __table_args__ = (UniqueConstraint("cache_key", name="uq_llm_cache_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cache_key: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)  # value_summary / context / ...
    model: Mapped[str] = mapped_column(String(60))
    system_prompt: Mapped[str | None] = mapped_column(Text)
    user_prompt: Mapped[str] = mapped_column(Text)
    response: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class ApiUsage(Base):
    """Daily request counter per source, to honour free-tier budgets locally."""

    __tablename__ = "api_usage"
    __table_args__ = (UniqueConstraint("source", "usage_date", name="uq_api_usage_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(40), index=True)
    usage_date: Mapped[str] = mapped_column(String(10), index=True)  # YYYY-MM-DD (UTC)
    count: Mapped[int] = mapped_column(Integer, default=0)


class Bet(Base):
    """A bet the user has flagged/placed, with the model's read at the time and its
    realised result. The ledger that turns the tool's value calls into measurable
    ROI / hit-rate / calibration. Numbers (odds, model prob, edge) are copied in at
    log time so later model/data changes never rewrite the record.

    Match-market bets (match_result / btts / match_total_goals) settle automatically
    from the fixture's full-time score; player props are settled by hand (we don't
    ingest per-player match events), so their status stays 'open' until graded.
    """

    __tablename__ = "bets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    fixture_id: Mapped[int | None] = mapped_column(Integer, index=True)
    scope: Mapped[str] = mapped_column(String(10))  # "match" | "player"
    market: Mapped[str] = mapped_column(String(40))
    selection: Mapped[str] = mapped_column(String(80))
    line: Mapped[float | None] = mapped_column(Float)
    player: Mapped[str | None] = mapped_column(String(80))
    side: Mapped[str | None] = mapped_column(String(4))  # home | away (player props)

    decimal_odds: Mapped[float] = mapped_column(Float)
    stake: Mapped[float] = mapped_column(Float)
    model_probability: Mapped[float | None] = mapped_column(Float)
    fair_probability: Mapped[float | None] = mapped_column(Float)
    edge: Mapped[float | None] = mapped_column(Float)
    ev_per_unit: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[str | None] = mapped_column(String(20))

    status: Mapped[str] = mapped_column(String(10), default="open", index=True)  # open|won|lost|void
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    profit: Mapped[float | None] = mapped_column(Float)  # net units: win=stake*(odds-1), lost=-stake, void=0
    note: Mapped[str | None] = mapped_column(Text)

    # Closing line value: the market's sharpest (latest) read vs the price we took.
    # Beating the close consistently is the strongest signal of a real edge.
    closing_odds: Mapped[float | None] = mapped_column(Float)
    closing_fair_probability: Mapped[float | None] = mapped_column(Float)
    clv: Mapped[float | None] = mapped_column(Float)  # decimal_odds/closing_odds - 1


class CalibrationRun(Base):
    """Cached output of a (slow, network-heavy) LOO backtest so the UI can show how
    well-calibrated the models are without re-running it on every request."""

    __tablename__ = "calibration_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    competition: Mapped[str] = mapped_column(String(40))
    season: Mapped[str] = mapped_column(String(20))
    payload: Mapped[str] = mapped_column(Text)  # JSON: {prop_key: {...metrics, buckets}}


class PlayerMatchStat(Base):
    """A player's actual event line from one finished fixture (API-Football
    /fixtures/players). The most direct WC2026 form: it both settles player-prop
    bets from real outcomes and aggregates into live tournament per-90 rates."""

    __tablename__ = "player_match_stats"
    __table_args__ = (
        UniqueConstraint("fixture_id", "name_key", name="uq_pms_fixture_player"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fixture_id: Mapped[int] = mapped_column(Integer, index=True)
    name_key: Mapped[str | None] = mapped_column(String(120), index=True)
    player_name: Mapped[str | None] = mapped_column(String(120))
    team_id: Mapped[int | None] = mapped_column(Integer)

    minutes: Mapped[int | None] = mapped_column(Integer)
    goals: Mapped[int | None] = mapped_column(Integer)
    assists: Mapped[int | None] = mapped_column(Integer)
    shots: Mapped[int | None] = mapped_column(Integer)
    shots_on: Mapped[int | None] = mapped_column(Integer)
    fouls_committed: Mapped[int | None] = mapped_column(Integer)
    fouls_drawn: Mapped[int | None] = mapped_column(Integer)
    yellow: Mapped[int | None] = mapped_column(Integer)
    red: Mapped[int | None] = mapped_column(Integer)

    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    source: Mapped[str] = mapped_column(String(40), default="api-football")


class TeamGroup(Base):
    """Which World Cup group (A–L) a team is drawn into, from API-Football standings.
    The authoritative group labels for the bracket — fixtures only carry a matchday
    number, so this maps each team to its group so the wallchart can be built."""

    __tablename__ = "team_groups"
    __table_args__ = (
        UniqueConstraint("team_id", "season", name="uq_team_group_season"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    team_id: Mapped[int] = mapped_column(Integer, index=True)
    team_name: Mapped[str | None] = mapped_column(String(80))
    name_key: Mapped[str | None] = mapped_column(String(120), index=True)
    season: Mapped[str] = mapped_column(String(20), index=True)
    group_label: Mapped[str] = mapped_column(String(4), index=True)  # "A".."L"

    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    source: Mapped[str] = mapped_column(String(40), default="api-football")


class SimState(Base):
    """Persisted state of the predicted-bracket simulation (a fun feature, not a bet
    input). Holds only seeds, not outcomes: a global seed plus per-group and per-match
    re-roll counters. The bracket is recomputed deterministically from these + the real
    results on every read, so re-simulating one unit cascades through the bracket while
    everything else stays stable."""

    __tablename__ = "sim_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    global_seed: Mapped[int] = mapped_column(Integer, default=1)
    # JSON maps: {group_label: reroll_count} and {match_key: reroll_count}
    group_rerolls: Mapped[str] = mapped_column(Text, default="{}")
    match_rerolls: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
