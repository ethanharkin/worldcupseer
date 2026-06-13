"""Shared model types: adjustment factors, model outputs, and helpers.

Every prop model returns a `PropProbability`. It is deliberately verbose — it
carries not just the number but *why*: the base rate, each adjustment factor (with
whether it was actually applied), the expected value (Poisson mean), the sample
size behind it, a confidence band, and any caveats. This is what lets the UI and
the LLM summaries explain a bet honestly, and what makes "insufficient data" a
first-class result instead of a silent zero.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.services.freshness import confidence_from_sample


@dataclass
class AdjustmentFactor:
    """A single multiplicative adjustment to a base rate.

    `applied=False` means the data needed to compute it was missing, so it was
    held at the neutral value (usually 1.0). The factor still appears in the
    output so the gap is visible rather than hidden.
    """

    name: str
    value: float
    applied: bool
    basis: str = ""


@dataclass
class PropProbability:
    market: str  # e.g. "shots", "anytime_goalscorer", "team_corners"
    selection: str  # e.g. "Lionel Messi", "Argentina", "Over"
    line: float | None = None

    probability: float | None = None  # None when insufficient data
    expected: float | None = None  # the Poisson mean / lambda behind it

    base_rate: float | None = None  # per-90 (or per-match) rate before adjustment
    factors: list[AdjustmentFactor] = field(default_factory=list)

    confidence: str = "insufficient"
    sample_matches: int | None = None
    sample_minutes: int | None = None

    insufficient: bool = False
    notes: list[str] = field(default_factory=list)

    def add_note(self, note: str) -> None:
        self.notes.append(note)

    @property
    def applied_factor_product(self) -> float:
        prod = 1.0
        for f in self.factors:
            prod *= f.value
        return prod


def insufficient(
    market: str,
    selection: str,
    reason: str,
    *,
    line: float | None = None,
    sample_matches: int | None = None,
    sample_minutes: int | None = None,
) -> PropProbability:
    """Build an explicit insufficient-data result. Never returns a number."""
    return PropProbability(
        market=market,
        selection=selection,
        line=line,
        probability=None,
        confidence="insufficient",
        sample_matches=sample_matches,
        sample_minutes=sample_minutes,
        insufficient=True,
        notes=[reason],
    )


def derive_confidence(
    sample_matches: int | None,
    sample_minutes: int | None,
    factors: list[AdjustmentFactor],
    *,
    stale: bool = False,
) -> str:
    """Confidence from sample size, demoted when key factors couldn't be applied.

    Sample size sets the ceiling; each unapplied factor that materially shapes the
    estimate (opponent strength, expected minutes) knocks it down a notch, because
    an unadjusted estimate is less trustworthy than an adjusted one.
    """
    band = confidence_from_sample(sample_matches, sample_minutes, stale=stale)
    order = ["insufficient", "low", "medium", "high"]
    idx = order.index(band)
    unapplied_key = sum(
        1 for f in factors if not f.applied and f.name in {"opponent", "minutes"}
    )
    idx = max(0, idx - unapplied_key)
    return order[idx]
