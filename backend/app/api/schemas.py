"""Pydantic response models for the REST API.

These shape what the frontend consumes. Freshness/confidence are attached to data
payloads so the UI can render staleness and sample-size honestly everywhere.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class FreshnessOut(BaseModel):
    fetched_at: datetime | None
    age_seconds: float | None
    label: str
    is_stale: bool


class TeamOut(BaseModel):
    id: int
    name: str
    country: str | None = None
    logo_url: str | None = None


class FixtureOut(BaseModel):
    id: int
    round: str | None
    stage: str | None
    kickoff_utc: datetime | None
    status_short: str | None
    venue_name: str | None
    venue_city: str | None
    neutral_venue: bool
    referee: str | None
    home_team: TeamOut | None
    away_team: TeamOut | None
    home_goals: int | None
    away_goals: int | None
    freshness: FreshnessOut


class LineupPlayerOut(BaseModel):
    player_id: int | None
    player_name: str | None
    is_starter: bool
    position: str | None
    grid: str | None
    shirt_number: int | None


class LineupTeamOut(BaseModel):
    team: TeamOut | None
    formation: str | None
    is_confirmed: bool
    players: list[LineupPlayerOut]


class FixtureLineupsOut(BaseModel):
    fixture_id: int
    home: LineupTeamOut | None
    away: LineupTeamOut | None
    freshness: FreshnessOut


class PlayerRateOut(BaseModel):
    player_name: str | None
    team_name: str | None
    source: str
    competition: str
    season: str
    matches: int | None
    minutes: int | None
    goals_per90: float | None
    assists_per90: float | None
    xg_per90: float | None
    xa_per90: float | None
    shots_per90: float | None
    sot_per90: float | None
    key_passes_per90: float | None
    fouls_committed_per90: float | None
    fouls_drawn_per90: float | None
    yellow_per90: float | None
    red_per90: float | None
    sot_conversion: float | None
    confidence: str
    freshness: FreshnessOut


class OddsOut(BaseModel):
    id: int
    fixture_id: int | None
    bookmaker: str
    market: str
    selection: str
    line: float | None
    price_decimal: float
    is_manual: bool
    freshness: FreshnessOut


class ManualOddsIn(BaseModel):
    fixture_id: int | None = None
    market: str
    selection: str
    price_decimal: float
    line: float | None = None
    bookmaker: str = "paddypower"


class AdjustmentFactorOut(BaseModel):
    name: str
    value: float
    applied: bool
    basis: str


class PropOut(BaseModel):
    market: str
    selection: str
    line: float | None
    probability: float | None
    expected: float | None
    base_rate: float | None
    confidence: str
    sample_matches: int | None
    sample_minutes: int | None
    insufficient: bool
    factors: list[AdjustmentFactorOut]
    notes: list[str]


class DeviggedOutcomeOut(BaseModel):
    selection: str
    price_decimal: float
    implied: float
    fair: float


class DeviggedMarketOut(BaseModel):
    bookmaker: str
    market: str
    line: float | None
    devigged: bool
    overround: float | None
    is_manual: bool
    outcomes: list[DeviggedOutcomeOut]


class PlayerPropEntry(BaseModel):
    player: str
    position: str | None = None
    probability: float
    confidence: str
    line: float | None = None
    exp_minutes: float | None = None
    minutes_basis: str | None = None


class TeamPlayerBoard(BaseModel):
    team: str
    scorers: list[PlayerPropEntry]
    foulers: list[PlayerPropEntry]
    cards: list[PlayerPropEntry]


class PlayerBoardOut(BaseModel):
    fixture_id: int
    source_note: str
    home: TeamPlayerBoard
    away: TeamPlayerBoard


class ModelProbOut(BaseModel):
    market: str
    selection: str
    probability: float
    fair_odds: float | None


class ModelBoardOut(BaseModel):
    home_team: str
    away_team: str
    home_xg: float
    away_xg: float
    home_elo: float | None = None
    away_elo: float | None = None
    confidence: str
    note: str
    elo_note: str = ""
    rows: list[ModelProbOut]


class StatsbombMatchOut(BaseModel):
    match_id: int
    home: str
    away: str
    stage: str


class DuelOut(BaseModel):
    kind: str
    defender_name: str
    defender_team: str
    defender_position: str
    attacker_name: str
    attacker_team: str
    attacker_position: str
    defender_fouls_committed_per90: float | None
    attacker_fouls_drawn_per90: float | None
    solo_fouls_expected: float | None
    duel_fouls_expected: float | None
    elevation: float | None
    foul_line: float | None
    foul_prob: float | None
    card_prob: float | None
    confidence: str
    insufficient: bool
    notes: list[str]


class ValueOut(BaseModel):
    market: str
    selection: str
    line: float | None
    bookmaker: str
    model_probability: float
    decimal_odds: float
    implied_probability: float
    fair_probability: float
    devigged: bool
    overround: float | None
    edge: float
    ev_per_unit: float
    is_value: bool
    full_kelly_fraction: float
    kelly_multiplier: float
    suggested_stake: float | None
    confidence: str
    notes: list[str]
    summary: str | None = None


class IngestionLogOut(BaseModel):
    id: int
    started_at: datetime
    source: str
    endpoint: str
    status: str
    rows_written: int
    requests_used: int
    message: str | None


class SourceHealthOut(BaseModel):
    source: str
    last_run: datetime | None
    last_status: str | None
    rows_total: int
    requests_today: int
    daily_budget: int | None
    key_configured: bool


class StatusOut(BaseModel):
    app: str
    version: str
    database: str
    sources: list[SourceHealthOut]
