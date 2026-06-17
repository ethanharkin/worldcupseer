"""Bet ledger: record flagged/placed bets, settle them, report performance.

The honest accounting layer. Numbers are copied onto the Bet row at log time, so
later data/model changes can't rewrite history. Match-market bets settle from the
fixture's full-time score; player props are settled by hand (no per-player match
events are ingested), so they stay 'open' until the user grades them — never
auto-guessed.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import FINISHED_STATUSES, Bet, Fixture, PlayerMatchStat, utcnow
from app.ingestion.team_aliases import canonical_team_key
from app.ingestion.util import name_key

_AUTO_MARKETS = {"match_result", "btts", "match_total_goals"}
# Player-prop markets graded from a player's actual fixture line (PlayerMatchStat).
_PLAYER_MARKETS = {
    "anytime_goalscorer", "anytime_assist", "shots", "shots_on_target",
    "player_fouls", "player_card",
}


def record_bet(session: Session, data: dict) -> Bet:
    """Create a bet from a value assessment + a stake. Stores the model's read now."""
    bet = Bet(
        fixture_id=data.get("fixture_id"),
        scope=data.get("scope", "match"),
        market=data["market"],
        selection=data["selection"],
        line=data.get("line"),
        player=data.get("player"),
        side=data.get("side"),
        decimal_odds=data["decimal_odds"],
        stake=data["stake"],
        model_probability=data.get("model_probability"),
        fair_probability=data.get("fair_probability"),
        edge=data.get("edge"),
        ev_per_unit=data.get("ev_per_unit"),
        confidence=data.get("confidence"),
        note=data.get("note"),
    )
    session.add(bet)
    session.commit()
    session.refresh(bet)
    return bet


def list_bets(session: Session) -> list[Bet]:
    return list(
        session.execute(select(Bet).order_by(Bet.created_at.desc())).scalars()
    )


def _apply_result(bet: Bet, result: str) -> None:
    """Set status + profit for a graded bet. result in won|lost|void."""
    bet.status = result
    bet.settled_at = utcnow()
    if result == "won":
        bet.profit = round(bet.stake * (bet.decimal_odds - 1.0), 4)
    elif result == "lost":
        bet.profit = round(-bet.stake, 4)
    else:  # void / push — stake returned
        bet.profit = 0.0


def settle_bet_manual(session: Session, bet_id: int, result: str) -> Bet | None:
    if result not in {"won", "lost", "void", "open"}:
        return None
    bet = session.get(Bet, bet_id)
    if bet is None:
        return None
    if result == "open":  # un-settle (correct a mistake)
        bet.status = "open"
        bet.settled_at = None
        bet.profit = None
    else:
        _apply_result(bet, result)
    session.commit()
    session.refresh(bet)
    return bet


def delete_bet(session: Session, bet_id: int) -> bool:
    bet = session.get(Bet, bet_id)
    if bet is None:
        return False
    session.delete(bet)
    session.commit()
    return True


def _grade_match_bet(bet: Bet, fx: Fixture) -> str | None:
    """Return won|lost|void for an auto-gradable match bet, or None if it can't be
    graded yet (not finished, no score, or selection can't be matched — never guess)."""
    if fx.status_short not in FINISHED_STATUSES or fx.home_goals is None or fx.away_goals is None:
        return None
    hg, ag = fx.home_goals, fx.away_goals

    if bet.market == "match_result":
        winner = "home" if hg > ag else "away" if ag > hg else "draw"
        sel = name_key(bet.selection)
        if sel == "draw":
            picked = "draw"
        else:
            bk = canonical_team_key(bet.selection) or sel
            home_k = canonical_team_key(fx.home_team.name) if fx.home_team else None
            away_k = canonical_team_key(fx.away_team.name) if fx.away_team else None
            home_nk = name_key(fx.home_team.name) if fx.home_team else None
            away_nk = name_key(fx.away_team.name) if fx.away_team else None
            if bk == home_k or sel == home_nk:
                picked = "home"
            elif bk == away_k or sel == away_nk:
                picked = "away"
            else:
                return None  # can't match selection to a team — leave open, don't guess
        return "won" if picked == winner else "lost"

    if bet.market == "btts":
        yes = hg > 0 and ag > 0
        pick_yes = bet.selection.strip().lower() in {"yes", "btts yes"}
        return "won" if yes == pick_yes else "lost"

    if bet.market == "match_total_goals":
        if bet.line is None:
            return None
        total = hg + ag
        if total == bet.line:
            return "void"
        is_over = bet.selection.strip().lower().startswith("over")
        over_hit = total > bet.line
        return "won" if over_hit == is_over else "lost"

    return None


def _find_match_stat(session: Session, fixture_id: int, player: str) -> PlayerMatchStat | None:
    """Locate a player's fixture line. Squad names ('J. Quiñones') differ from the
    stats feed's full names ('Julián Quiñones'), so fall back to a UNIQUE
    all-tokens-contained match — ambiguous (0 or >1) returns None, never a guess."""
    nk = name_key(player)
    exact = session.execute(
        select(PlayerMatchStat).where(
            PlayerMatchStat.fixture_id == fixture_id,
            PlayerMatchStat.name_key == nk,
        )
    ).scalar_one_or_none()
    if exact is not None:
        return exact
    tokens = [t for t in (nk or "").split() if len(t) > 1]
    if not tokens:
        return None
    rows = session.execute(
        select(PlayerMatchStat).where(PlayerMatchStat.fixture_id == fixture_id)
    ).scalars().all()
    cands = [r for r in rows if r.name_key and all(t in r.name_key for t in tokens)]
    return cands[0] if len(cands) == 1 else None


def _grade_player_bet(session: Session, bet: Bet, fx: Fixture) -> str | None:
    """Grade a player-prop bet from the player's actual line (PlayerMatchStat), or
    None if it can't be graded yet (fixture not finished, or no line ingested —
    never guessed). A player who didn't feature (0 minutes) voids — books refund
    props on a no-show."""
    if fx.status_short not in FINISHED_STATUSES:
        return None
    stat = _find_match_stat(session, bet.fixture_id, bet.player or bet.selection)
    if stat is None:
        return None  # player line not ingested yet / name not matched
    if not stat.minutes:
        return "void"  # did not play

    line = bet.line
    if bet.market == "anytime_goalscorer":
        return "won" if (stat.goals or 0) > 0 else "lost"
    if bet.market == "anytime_assist":
        return "won" if (stat.assists or 0) > 0 else "lost"
    if bet.market == "player_card":
        return "won" if (stat.yellow or 0) + (stat.red or 0) > 0 else "lost"
    if bet.market in {"shots", "shots_on_target", "player_fouls"} and line is not None:
        actual = {
            "shots": stat.shots, "shots_on_target": stat.shots_on,
            "player_fouls": stat.fouls_committed,
        }[bet.market] or 0
        if actual == line:
            return "void"  # exact push (rare with .5 lines)
        return "won" if actual > line else "lost"
    return None


def settle_open_match_bets(session: Session) -> dict:
    """Auto-grade every open bet whose fixture has finished — match markets from the
    full-time score, player props from the player's actual line. Bets that can't be
    graded yet (no result / no player line) are left untouched, never guessed."""
    open_bets = list(
        session.execute(select(Bet).where(Bet.status == "open")).scalars()
    )
    settled = 0
    skipped = 0
    for bet in open_bets:
        if bet.fixture_id is None:
            skipped += 1
            continue
        fx = session.get(Fixture, bet.fixture_id)
        if fx is None:
            skipped += 1
            continue
        if bet.scope == "match" and bet.market in _AUTO_MARKETS:
            result = _grade_match_bet(bet, fx)
        elif bet.scope == "player" and bet.market in _PLAYER_MARKETS:
            result = _grade_player_bet(session, bet, fx)
        else:
            result = None
        if result is None:
            skipped += 1
            continue
        _apply_result(bet, result)
        settled += 1
    if settled:
        session.commit()
    return {"settled": settled, "skipped": skipped, "open_before": len(open_bets)}


def capture_closing_lines(session: Session) -> dict:
    """Snapshot the current (closing) de-vigged price for each bet's market and
    compute CLV = your_odds / closing_odds − 1 (positive = you beat the close).

    Match markets read the live de-vigged market; player props use the latest saved
    manual price. Bets whose market has no current price are left untouched — CLV is
    never fabricated. Re-runnable: call again near kickoff for the true closing line.
    """
    from app.services.props_service import _line_key, _player_prop_prices
    from app.services.value_service import (
        assess_fixture_markets,
        assess_fixture_player_market,
    )

    bets = list(session.execute(select(Bet)).scalars())
    market_cache: dict[int, list] = {}
    captured = 0
    for bet in bets:
        if bet.fixture_id is None:
            continue
        closing_odds = closing_fair = None

        if bet.scope == "match":
            if bet.fixture_id not in market_cache:
                market_cache[bet.fixture_id] = assess_fixture_markets(session, bet.fixture_id)
            sel = name_key(bet.selection)
            for a in market_cache[bet.fixture_id]:
                if a.market != bet.market or name_key(a.selection) != sel:
                    continue
                if bet.line is not None and not (
                    a.line is not None and abs(a.line - bet.line) < 1e-9
                ):
                    continue
                closing_odds, closing_fair = a.decimal_odds, a.fair_probability
                break
        else:  # player prop — use the latest saved manual price as the close
            saved = _player_prop_prices(session, bet.fixture_id).get(
                (bet.market, bet.player, _line_key(bet.line))
            )
            if saved and saved.get("over") and bet.side in {"home", "away"}:
                a = assess_fixture_player_market(
                    session, bet.fixture_id, player=bet.player, side=bet.side,
                    market=bet.market, over_odds=saved["over"],
                    under_odds=saved.get("under"), line=bet.line,
                )
                if a is not None:
                    closing_odds, closing_fair = a.decimal_odds, a.fair_probability

        if closing_odds:
            bet.closing_odds = closing_odds
            bet.closing_fair_probability = closing_fair
            bet.clv = round(bet.decimal_odds / closing_odds - 1.0, 4)
            captured += 1
    if captured:
        session.commit()
    return {"captured": captured, "total": len(bets)}


def summary(bets: list[Bet]) -> dict:
    """Aggregate performance over a list of bets."""
    won = [b for b in bets if b.status == "won"]
    lost = [b for b in bets if b.status == "lost"]
    void = [b for b in bets if b.status == "void"]
    settled = won + lost + void
    decided = won + lost  # void doesn't count toward hit-rate
    open_bets = [b for b in bets if b.status == "open"]

    staked = round(sum(b.stake for b in settled), 4)
    profit = round(sum((b.profit or 0.0) for b in settled), 4)
    roi = round(profit / staked, 4) if staked > 0 else None
    hit_rate = round(len(won) / len(decided), 4) if decided else None
    # Calibration check: did flagged bets win as often as the model said?
    avg_model_prob = (
        round(sum((b.model_probability or 0.0) for b in decided) / len(decided), 4)
        if decided else None
    )
    avg_edge = (
        round(sum((b.edge or 0.0) for b in decided) / len(decided), 4)
        if decided else None
    )
    with_clv = [b for b in bets if b.clv is not None]
    avg_clv = (
        round(sum(b.clv for b in with_clv) / len(with_clv), 4) if with_clv else None
    )
    return {
        "n": len(bets),
        "open": len(open_bets),
        "won": len(won),
        "lost": len(lost),
        "void": len(void),
        "staked": staked,
        "profit": profit,
        "roi": roi,
        "hit_rate": hit_rate,
        "avg_model_prob": avg_model_prob,
        "avg_edge": avg_edge,
        "avg_clv": avg_clv,
        "clv_n": len(with_clv),
    }
