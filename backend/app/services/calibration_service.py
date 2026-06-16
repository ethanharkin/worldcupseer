"""Surface model calibration: the cached LOO backtest (model spine vs reality) and
the live calibration of the bet ledger (what the model said vs what actually
happened). Both are honest reliability checks — never fabricated; empty when there
is no data yet.
"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Bet, CalibrationRun, utcnow


def save_backtest(session: Session, competition_id: int, season_id: int, report: dict) -> CalibrationRun:
    """Persist a backtest report (dict[str, PropCalibration]) for the UI to read."""
    payload = {
        key: {
            "prop": c.prop, "n": c.n, "base_rate": c.base_rate,
            "mean_pred": c.mean_pred, "brier": c.brier, "log_loss": c.log_loss,
            "buckets": c.buckets, "note": c.note,
        }
        for key, c in report.items()
    }
    row = CalibrationRun(
        competition=str(competition_id), season=str(season_id),
        payload=json.dumps(payload),
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def latest_backtest(session: Session) -> dict | None:
    row = session.execute(
        select(CalibrationRun).order_by(CalibrationRun.created_at.desc())
    ).scalars().first()
    if row is None:
        return None
    return {
        "created_at": row.created_at,
        "competition": row.competition,
        "season": row.season,
        "props": json.loads(row.payload),
    }


def _reliability_buckets(preds: list[float], outs: list[int], width: float = 0.2) -> list[dict]:
    buckets: list[dict] = []
    lo = 0.0
    while lo < 1.0 - 1e-9:
        hi = lo + width
        idx = [
            i for i, p in enumerate(preds)
            if lo <= p < hi or (hi >= 1.0 and p >= 1.0)
        ]
        if idx:
            buckets.append({
                "range": f"{lo:.1f}-{hi:.1f}",
                "n": len(idx),
                "mean_pred": round(sum(preds[i] for i in idx) / len(idx), 3),
                "observed": round(sum(outs[i] for i in idx) / len(idx), 3),
            })
        lo = hi
    return buckets


def ledger_calibration(bets: list[Bet]) -> dict:
    """Live calibration from settled bets: did flagged bets win as often as the model
    said? Brier score + reliability buckets over decided (won/lost) bets."""
    decided = [
        b for b in bets
        if b.status in ("won", "lost") and b.model_probability is not None
    ]
    n = len(decided)
    if n == 0:
        return {"n": 0, "brier": None, "mean_pred": None, "observed": None, "buckets": []}
    preds = [b.model_probability for b in decided]
    outs = [1 if b.status == "won" else 0 for b in decided]
    brier = round(sum((p - o) ** 2 for p, o in zip(preds, outs)) / n, 4)
    return {
        "n": n,
        "brier": brier,
        "mean_pred": round(sum(preds) / n, 4),
        "observed": round(sum(outs) / n, 4),
        "buckets": _reliability_buckets(preds, outs),
    }
