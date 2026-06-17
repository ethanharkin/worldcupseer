"""De-vig stored bookmaker odds into fair probabilities.

Groups OddsSnapshot rows by (bookmaker, market, line), keeps the latest price per
outcome, and removes the overround across each complete market. Single-sided
markets are returned with the raw implied probability and flagged `devigged=False`
— we never pretend to have removed a vig we couldn't.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import OddsSnapshot
from app.models.value import implied_probability, remove_vig_proportional


@dataclass
class DeviggedOutcome:
    selection: str
    price_decimal: float
    implied: float
    fair: float


@dataclass
class DeviggedMarket:
    bookmaker: str
    market: str
    line: float | None
    devigged: bool
    overround: float | None
    is_manual: bool
    outcomes: list[DeviggedOutcome] = field(default_factory=list)


def _group_key(row) -> tuple:
    return (row.bookmaker, row.market, row.line)


def devig_snapshots(rows: list) -> list[DeviggedMarket]:
    """Pure de-vig over OddsSnapshot-like rows (need bookmaker/market/selection/
    line/price_decimal/is_manual/fetched_at). Returns one DeviggedMarket per group.
    """
    # Keep the latest price per (group, selection).
    latest: dict[tuple, object] = {}
    for r in rows:
        key = (*_group_key(r), r.selection)
        cur = latest.get(key)
        if cur is None or r.fetched_at >= cur.fetched_at:
            latest[key] = r

    groups: dict[tuple, list] = {}
    for r in latest.values():
        groups.setdefault(_group_key(r), []).append(r)

    out: list[DeviggedMarket] = []
    for (bookmaker, market, line), members in groups.items():
        prices = [m.price_decimal for m in members]
        implied = [implied_probability(p) or 0.0 for p in prices]
        # remove_vig_proportional drops prices <= 1.0, so de-vig only when EVERY
        # member price is valid — otherwise `fair` would be shorter than `members`
        # and zip would mis-pair fair probabilities onto the wrong selections.
        all_valid = all(p and p > 1.0 for p in prices)
        if len(members) >= 2 and all_valid:
            fair, overround = remove_vig_proportional(prices)
            devigged = True
        else:
            fair = implied[:]  # single-sided or an invalid price present: no de-vig
            overround = None
            devigged = False
        out.append(
            DeviggedMarket(
                bookmaker=bookmaker,
                market=market,
                line=line,
                devigged=devigged,
                overround=round(overround, 4) if overround is not None else None,
                is_manual=any(getattr(m, "is_manual", False) for m in members),
                outcomes=[
                    DeviggedOutcome(
                        selection=m.selection,
                        price_decimal=m.price_decimal,
                        implied=round(ip, 4),
                        fair=round(fp, 4),
                    )
                    for m, ip, fp in zip(members, implied, fair)
                ],
            )
        )
    out.sort(key=lambda m: (m.bookmaker, m.market, m.line if m.line is not None else -1))
    return out


def devig_fixture(session: Session, fixture_id: int) -> list[DeviggedMarket]:
    rows = list(
        session.execute(
            select(OddsSnapshot).where(OddsSnapshot.fixture_id == fixture_id)
        ).scalars()
    )
    return devig_snapshots(rows)
