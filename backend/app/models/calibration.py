"""Honest backtest of the prop models against real StatsBomb event data.

Method: leave-one-match-out (LOO). For each player-match, we predict the prop
using the player's rate computed from *all their other matches in the tournament*
(never the match being predicted), then compare to what actually happened. This is
out-of-sample, so the reported calibration is real — not the flattering in-sample
fit you'd get by scoring a model on the data it was built from.

Reported per prop:
- n (sample size), base rate (observed frequency), mean prediction
- Brier score (lower better; 0.25 = always predicting 0.5)
- Log loss (lower better)
- a calibration table (predicted-probability buckets vs observed frequency)

Limitations are surfaced, not hidden: minutes are event-derived (injury-time
approximate); opponent/venue factors are NOT applied in the backtest (we isolate
the base rate × minutes core), so this measures the spine of the model. n is small
(one tournament), so treat the numbers as indicative, not definitive.
"""

from __future__ import annotations

import logging
import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from app.models.distributions import poisson_at_least_one, poisson_over

logger = logging.getLogger("worldcupseer.calibration")

try:
    from statsbombpy import sb

    _AVAILABLE = True
except Exception as exc:  # noqa: BLE001
    _AVAILABLE = False
    _IMPORT_ERROR = str(exc)
    sb = None  # type: ignore

# Reuse the exact minute/FT logic the ingest uses, so backtest == production spine.
from app.ingestion.statsbomb_source import _ft_minute, _player_minutes  # noqa: E402
from app.ingestion.util import name_key  # noqa: E402

_EPS = 1e-9


@dataclass
class PropCalibration:
    prop: str
    n: int = 0
    base_rate: float | None = None
    mean_pred: float | None = None
    brier: float | None = None
    log_loss: float | None = None
    buckets: list[dict[str, Any]] = field(default_factory=list)
    note: str = ""


@dataclass
class PlayerMatch:
    minutes: float = 0.0
    shots: int = 0
    goals: int = 0
    xg: float = 0.0


def _collect(competition_id: int, season_id: int) -> dict[str, list[PlayerMatch]]:
    """Per-player list of per-match actuals across the tournament."""
    matches = sb.matches(competition_id=competition_id, season_id=season_id)
    records: dict[str, list[PlayerMatch]] = defaultdict(list)
    for _, m in matches.iterrows():
        mid = int(m["match_id"])
        try:
            ev = sb.events(match_id=mid)
        except Exception as exc:  # noqa: BLE001
            logger.warning("events %s failed: %s", mid, exc)
            continue
        ft = _ft_minute(ev)
        mins, _meta = _player_minutes(ev, ft)
        shots: dict[str, int] = defaultdict(int)
        goals: dict[str, int] = defaultdict(int)
        xg: dict[str, float] = defaultdict(float)
        for _, e in ev[ev["type"] == "Shot"].iterrows():
            pk = name_key(str(e.get("player"))) if e.get("player") else None
            if not pk:
                continue
            shots[pk] += 1
            x = e.get("shot_statsbomb_xg")
            try:
                xv = float(x)
                if not math.isnan(xv):
                    xg[pk] += xv
            except (TypeError, ValueError):
                pass
            if str(e.get("shot_outcome", "")) == "Goal":
                goals[pk] += 1
        for pk, mn in mins.items():
            records[pk].append(
                PlayerMatch(minutes=mn, shots=shots.get(pk, 0),
                            goals=goals.get(pk, 0), xg=xg.get(pk, 0.0))
            )
    return records


def _metrics(prop: str, preds: list[float], outs: list[int], note: str) -> PropCalibration:
    n = len(preds)
    if n == 0:
        return PropCalibration(prop=prop, n=0, note="no eligible samples")
    brier = sum((p - o) ** 2 for p, o in zip(preds, outs)) / n
    ll = -sum(
        o * math.log(min(1 - _EPS, max(_EPS, p)))
        + (1 - o) * math.log(min(1 - _EPS, max(_EPS, 1 - p)))
        for p, o in zip(preds, outs)
    ) / n

    # Calibration buckets (width 0.1).
    buckets = []
    for lo in [i / 10 for i in range(10)]:
        hi = lo + 0.1
        idx = [i for i, p in enumerate(preds) if (lo <= p < hi or (hi == 1.0 and p == 1.0))]
        if not idx:
            continue
        buckets.append(
            {
                "range": f"{lo:.1f}-{hi:.1f}",
                "n": len(idx),
                "mean_pred": round(sum(preds[i] for i in idx) / len(idx), 3),
                "observed": round(sum(outs[i] for i in idx) / len(idx), 3),
            }
        )

    return PropCalibration(
        prop=prop,
        n=n,
        base_rate=round(sum(outs) / n, 4),
        mean_pred=round(sum(preds) / n, 4),
        brier=round(brier, 4),
        log_loss=round(ll, 4),
        buckets=buckets,
        note=note,
    )


def backtest_worldcup(
    competition_id: int,
    season_id: int,
    *,
    min_minutes_in_match: float = 20.0,
    min_history_minutes: float = 120.0,
) -> dict[str, PropCalibration]:
    """LOO backtest for anytime-goalscorer and shots-over-1.5. Network-heavy."""
    if not _AVAILABLE:
        raise RuntimeError(f"statsbombpy unavailable: {_IMPORT_ERROR}")

    records = _collect(competition_id, season_id)

    anytime_pred: list[float] = []
    anytime_out: list[int] = []
    shots_pred: list[float] = []
    shots_out: list[int] = []

    for _pk, recs in records.items():
        tot_min = sum(r.minutes for r in recs)
        tot_shots = sum(r.shots for r in recs)
        tot_goals = sum(r.goals for r in recs)  # noqa: F841 (kept for clarity/extension)
        tot_xg = sum(r.xg for r in recs)
        for r in recs:
            if r.minutes < min_minutes_in_match:
                continue
            other_min = tot_min - r.minutes
            if other_min < min_history_minutes:
                continue
            # Leave-one-out rates from the player's OTHER matches.
            xg_rate = (tot_xg - r.xg) / other_min * 90.0
            shot_rate = (tot_shots - r.shots) / other_min * 90.0

            lam_g = xg_rate * r.minutes / 90.0
            anytime_pred.append(poisson_at_least_one(lam_g))
            anytime_out.append(1 if r.goals >= 1 else 0)

            lam_s = shot_rate * r.minutes / 90.0
            shots_pred.append(poisson_over(1.5, lam_s))
            shots_out.append(1 if r.shots >= 2 else 0)

    note = (
        f"LOO, base rate × minutes spine only (no opponent/venue factors); "
        f"min {min_minutes_in_match:.0f} min played & {min_history_minutes:.0f} min history"
    )
    return {
        "anytime_goalscorer": _metrics("anytime_goalscorer", anytime_pred, anytime_out, note),
        "shots_over_1.5": _metrics("shots_over_1.5", shots_pred, shots_out, note),
    }
