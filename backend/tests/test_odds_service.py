"""Tests for de-vigging stored odds (pure grouping logic, no DB)."""

from dataclasses import dataclass
from datetime import datetime, timezone

from pytest import approx

from app.services.odds_service import devig_snapshots


@dataclass
class Row:
    bookmaker: str
    market: str
    selection: str
    line: float | None
    price_decimal: float
    fetched_at: datetime
    is_manual: bool = False


def _t(sec: int) -> datetime:
    return datetime(2026, 6, 13, 12, 0, sec, tzinfo=timezone.utc)


def test_two_way_market_devigs_to_one():
    rows = [
        Row("paddypower", "totals", "Over", 2.5, 1.90, _t(0)),
        Row("paddypower", "totals", "Under", 2.5, 1.90, _t(0)),
    ]
    [m] = devig_snapshots(rows)
    assert m.devigged is True
    assert sum(o.fair for o in m.outcomes) == approx(1.0, abs=1e-3)
    assert m.overround == approx(2 / 1.90 - 1, abs=1e-3)


def test_single_sided_not_devigged():
    rows = [Row("paddypower", "anytime_goalscorer", "Messi", None, 3.0, _t(0), is_manual=True)]
    [m] = devig_snapshots(rows)
    assert m.devigged is False
    assert m.overround is None
    assert m.is_manual is True
    assert m.outcomes[0].fair == approx(1 / 3.0, abs=1e-3)


def test_latest_price_per_outcome_wins():
    rows = [
        Row("paddypower", "totals", "Over", 2.5, 2.10, _t(0)),  # stale
        Row("paddypower", "totals", "Over", 2.5, 1.80, _t(10)),  # latest
        Row("paddypower", "totals", "Under", 2.5, 1.95, _t(10)),
    ]
    [m] = devig_snapshots(rows)
    over = next(o for o in m.outcomes if o.selection == "Over")
    assert over.price_decimal == 1.80


def test_invalid_price_does_not_misalign_outcomes():
    """A member with an invalid (<=1.0) price must not shorten the de-vigged list and
    mis-pair fair probabilities onto the wrong selections, nor fabricate a fair=1.0."""
    rows = [
        Row("paddypower", "totals", "Over", 2.5, 2.00, _t(0)),
        Row("paddypower", "totals", "Under", 2.5, 1.00, _t(0)),  # invalid odds
    ]
    [m] = devig_snapshots(rows)
    # one outcome per member, each kept against its own selection
    assert len(m.outcomes) == 2
    sels = {o.selection for o in m.outcomes}
    assert sels == {"Over", "Under"}
    # cannot honestly de-vig with a bad price → not devigged, no fabricated fair=1.0
    assert m.devigged is False
    over = next(o for o in m.outcomes if o.selection == "Over")
    assert over.fair == approx(0.5, abs=1e-3)  # raw implied 1/2.0, not a vig-removed 1.0


def test_groups_split_by_market_and_line():
    rows = [
        Row("paddypower", "totals", "Over", 2.5, 1.9, _t(0)),
        Row("paddypower", "totals", "Under", 2.5, 1.9, _t(0)),
        Row("paddypower", "totals", "Over", 3.5, 2.5, _t(0)),
        Row("paddypower", "totals", "Under", 3.5, 1.5, _t(0)),
    ]
    markets = devig_snapshots(rows)
    assert len(markets) == 2
    lines = sorted(m.line for m in markets)
    assert lines == [2.5, 3.5]
