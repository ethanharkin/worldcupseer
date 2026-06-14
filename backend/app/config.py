"""Application configuration, loaded from environment / .env.

All secrets and tunables live here. Nothing is hard-coded elsewhere.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo root = two levels up from this file (backend/app/config.py -> repo root).
REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"


class Settings(BaseSettings):
    """Typed settings sourced from environment variables / `.env`."""

    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Anthropic (language only) ---
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")
    anthropic_model: str = Field(default="claude-sonnet-4-6", alias="ANTHROPIC_MODEL")

    # --- API-Football ---
    api_football_key: str = Field(default="", alias="API_FOOTBALL_KEY")
    api_football_host: str = Field(
        default="v3.football.api-sports.io", alias="API_FOOTBALL_HOST"
    )
    api_football_daily_budget: int = Field(default=90, alias="API_FOOTBALL_DAILY_BUDGET")

    # --- The Odds API ---
    odds_api_key: str = Field(default="", alias="ODDS_API_KEY")
    odds_api_bookmakers: str = Field(default="paddypower", alias="ODDS_API_BOOKMAKERS")
    odds_api_regions: str = Field(default="uk", alias="ODDS_API_REGIONS")
    odds_api_daily_budget: int = Field(default=20, alias="ODDS_API_DAILY_BUDGET")

    # --- World Cup identifiers ---
    worldcup_league_id: int = Field(default=1, alias="WORLDCUP_LEAGUE_ID")
    worldcup_season: int = Field(default=2026, alias="WORLDCUP_SEASON")

    # --- World Football Elo (cross-confederation strength anchor) ---
    # eloratings.net is a free, no-key static TSV feed. The anchor weight is how
    # far the goal model leans on Elo vs the raw (pool-biased) rates, in [0,1].
    elo_source_url: str = Field(
        default="https://www.eloratings.net", alias="ELO_SOURCE_URL"
    )
    elo_daily_budget: int = Field(default=20, alias="ELO_DAILY_BUDGET")
    elo_anchor_weight: float = Field(default=0.5, alias="ELO_ANCHOR_WEIGHT")

    # --- Storage ---
    database_url: str = Field(
        default=f"sqlite:///{(DATA_DIR / 'worldcupseer.db').as_posix()}",
        alias="DATABASE_URL",
    )

    # --- Staking (conservative defaults; the tool encourages discipline) ---
    bankroll: float = Field(default=0.0, alias="BANKROLL")
    kelly_fraction: float = Field(default=0.25, alias="KELLY_FRACTION")  # quarter-Kelly
    max_stake: float = Field(default=0.0, alias="MAX_STAKE")  # 0 = no explicit cap

    # --- Server ---
    backend_host: str = Field(default="127.0.0.1", alias="BACKEND_HOST")
    backend_port: int = Field(default=8000, alias="BACKEND_PORT")

    @model_validator(mode="after")
    def _resolve_sqlite_path(self) -> "Settings":
        """Resolve a relative sqlite path against the repo root, so the DB location
        is stable no matter which directory the app/CLI is launched from."""
        url = self.database_url
        prefix = "sqlite:///"
        if url.startswith(prefix):
            raw = url[len(prefix):]
            if raw and raw != ":memory:" and not Path(raw).is_absolute():
                abs_path = (REPO_ROOT / raw).resolve()
                self.database_url = f"{prefix}{abs_path.as_posix()}"
        return self

    @property
    def odds_bookmaker_list(self) -> list[str]:
        return [b.strip() for b in self.odds_api_bookmakers.split(",") if b.strip()]

    @property
    def has_api_football(self) -> bool:
        return bool(self.api_football_key)

    @property
    def has_odds_api(self) -> bool:
        return bool(self.odds_api_key)

    @property
    def has_anthropic(self) -> bool:
        return bool(self.anthropic_api_key)


@lru_cache
def get_settings() -> Settings:
    """Cached settings singleton. Ensures the local data dir exists."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return Settings()
