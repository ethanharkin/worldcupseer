"""World Football Elo ingestion (eloratings.net).

A free, no-key static-TSV feed of national-team Elo ratings. Two files:
  - en.teams.tsv : code -> full name(s)        (col 0 = code, col 1 = primary name)
  - World.tsv    : current ratings             (col 0 = rank, col 2 = code, col 3 = Elo)

We join on the team code, canonicalise the name (so it meets the API-Football
spelling used by fixtures), and store one current row per team in `team_elo`.
Missing values are skipped, never guessed — a row without a numeric Elo is not
written. This is the cross-confederation strength anchor for the goal model.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import TeamElo, utcnow
from app.ingestion.budget import BudgetExceeded, reserve
from app.ingestion.http_client import RateLimitedClient
from app.ingestion.logging import ingestion_run
from app.ingestion.team_aliases import canonical_team_key
from app.ingestion.util import to_float, to_int

SOURCE = "eloratings"
_TEAMS_FILE = "/en.teams.tsv"
_RATINGS_FILE = "/World.tsv"


def _parse_teams(text: str) -> dict[str, str]:
    """code -> primary full name."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        code, name = parts[0].strip(), parts[1].strip()
        if code and name and code not in out:
            out[code] = name
    return out


def ingest_elo_ratings(session: Session) -> int:
    """Fetch current World Football Elo ratings and upsert into `team_elo`.

    Returns the number of team rows written. Two HTTP requests (teams + ratings),
    guarded by the local daily budget. Safe to re-run: each team's row is replaced.
    """
    settings = get_settings()
    with ingestion_run(session, SOURCE, "ratings") as result:
        try:
            reserve(session, SOURCE, settings.elo_daily_budget, 2)
        except BudgetExceeded as exc:
            result.status = "skipped"
            result.message = str(exc)
            return 0

        with RateLimitedClient(
            base_url=settings.elo_source_url, min_interval_s=1.0
        ) as client:
            teams_txt = client.get_text(_TEAMS_FILE)
            ratings_txt = client.get_text(_RATINGS_FILE)
        result.requests_used = 2

        code_to_name = _parse_teams(teams_txt)

        written = 0
        seen: set[str] = set()
        for line in ratings_txt.splitlines():
            parts = line.split("\t")
            if len(parts) < 4:
                continue
            rank = to_int(parts[0])
            code = parts[2].strip()
            elo = to_float(parts[3])
            if elo is None or not code:
                continue  # no usable rating — skip, never fabricate
            name = code_to_name.get(code, code)
            key = canonical_team_key(name)
            if not key or key in seen:
                continue
            seen.add(key)

            row = session.execute(
                select(TeamElo).where(TeamElo.name_key == key)
            ).scalar_one_or_none()
            if row is None:
                row = TeamElo(name_key=key)
                session.add(row)
            row.team_name = name
            row.code = code
            row.elo = elo
            row.rank = rank
            row.source = SOURCE
            row.fetched_at = utcnow()  # bump freshness on re-ingest, not just on insert
            written += 1

        session.commit()
        result.rows_written = written
        return written
