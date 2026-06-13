"""Value-betting math: implied probability, de-vigging, edge, EV, fractional Kelly.

This is where the model meets the market. The chain:

    decimal odds → implied probability → de-vig (remove the bookmaker's margin)
                 → edge = model − fair → EV per unit → fractional-Kelly stake

De-vigging matters: the raw implied probability is margin-loaded, so comparing the
model against it understates the bookmaker's true assessment. We remove the
overround so the comparison is against *fair* odds.

Honesty: when only one side of a market is available we cannot remove the vig, so
we say so (`devigged=False`) and compare against the raw implied probability rather
than pretending. Staking is conservative by default (fractional Kelly, caps).
"""

from __future__ import annotations

from dataclasses import dataclass, field


def implied_probability(decimal_odds: float) -> float | None:
    """1 / decimal odds. None for invalid (<= 1.0) odds."""
    if decimal_odds is None or decimal_odds <= 1.0:
        return None
    return 1.0 / decimal_odds


def remove_vig_proportional(decimal_prices: list[float]) -> tuple[list[float], float]:
    """Proportional (normalised) de-vig over a complete, mutually-exclusive market.

    Returns (fair_probs, overround) where overround = sum(implied) − 1. Suitable
    for two-way (Over/Under, Yes/No) and exhaustive multi-way (1X2, correct score)
    markets. NOT valid for non-exclusive markets (e.g. anytime scorer across many
    players) — the caller must de-vig those as per-player Yes/No pairs instead.
    """
    implied = [1.0 / p for p in decimal_prices if p and p > 1.0]
    s = sum(implied)
    if s <= 0:
        return [], 0.0
    return [ip / s for ip in implied], s - 1.0


def devig_two_way(over_price: float, under_price: float) -> tuple[float, float, float]:
    """De-vig a two-way market. Returns (fair_over, fair_under, overround)."""
    fair, overround = remove_vig_proportional([over_price, under_price])
    return fair[0], fair[1], overround


def expected_value(model_prob: float, decimal_odds: float) -> float:
    """EV per 1 unit staked: p·(odds) − 1 (positive = profitable in expectation)."""
    return model_prob * decimal_odds - 1.0


def kelly_fraction(model_prob: float, decimal_odds: float) -> float:
    """Full-Kelly fraction of bankroll. Clamped at 0 (never suggests a -EV bet)."""
    b = decimal_odds - 1.0
    if b <= 0:
        return 0.0
    q = 1.0 - model_prob
    f = (b * model_prob - q) / b
    return max(0.0, f)


@dataclass
class ValueAssessment:
    market: str
    selection: str
    line: float | None
    bookmaker: str

    model_probability: float
    decimal_odds: float
    implied_probability: float
    fair_probability: float  # de-vigged where possible, else == implied
    devigged: bool
    overround: float | None

    edge: float  # model − fair (probability points)
    ev_per_unit: float  # model·odds − 1
    is_value: bool

    full_kelly_fraction: float
    kelly_multiplier: float
    suggested_stake: float | None  # bankroll · multiplier · full_kelly, capped

    confidence: str = "insufficient"
    notes: list[str] = field(default_factory=list)
    # Optional LLM-written explanation (language only; never a source of numbers).
    summary: str | None = None


def assess_value(
    *,
    market: str,
    selection: str,
    model_probability: float,
    decimal_odds: float,
    bookmaker: str = "paddypower",
    line: float | None = None,
    fair_probability: float | None = None,
    overround: float | None = None,
    confidence: str = "insufficient",
    kelly_multiplier: float = 0.25,
    bankroll: float | None = None,
    max_stake: float | None = None,
) -> ValueAssessment:
    """Assess one model probability against one bookmaker price.

    `fair_probability` (de-vigged) should be supplied when the complement price is
    known; otherwise we fall back to the raw implied probability and flag it.
    """
    notes: list[str] = []
    implied = implied_probability(decimal_odds)
    if implied is None:
        raise ValueError(f"invalid decimal odds: {decimal_odds}")

    devigged = fair_probability is not None
    fair = fair_probability if devigged else implied
    if not devigged:
        notes.append("single-sided price — vig not removed; comparing vs raw implied")

    edge = model_probability - fair
    ev = expected_value(model_probability, decimal_odds)
    is_value = edge > 0 and ev > 0

    full_k = kelly_fraction(model_probability, decimal_odds)
    suggested = None
    if bankroll is not None and full_k > 0:
        suggested = bankroll * kelly_multiplier * full_k
        if max_stake is not None:
            suggested = min(suggested, max_stake)
        suggested = min(suggested, bankroll)
        suggested = round(suggested, 2)

    if confidence in {"insufficient", "low"} and is_value:
        notes.append(f"edge rests on {confidence} confidence — size down or pass")

    return ValueAssessment(
        market=market,
        selection=selection,
        line=line,
        bookmaker=bookmaker,
        model_probability=round(model_probability, 4),
        decimal_odds=decimal_odds,
        implied_probability=round(implied, 4),
        fair_probability=round(fair, 4),
        devigged=devigged,
        overround=round(overround, 4) if overround is not None else None,
        edge=round(edge, 4),
        ev_per_unit=round(ev, 4),
        is_value=is_value,
        full_kelly_fraction=round(full_k, 4),
        kelly_multiplier=kelly_multiplier,
        suggested_stake=suggested,
        confidence=confidence,
        notes=notes,
    )
