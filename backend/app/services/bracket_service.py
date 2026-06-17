"""Predicted-bracket simulation — a for-fun World Cup wallchart.

Blends the *real* tournament with the model's predictions: played group matches use
their real score (locked), every unplayed match is sampled from the same goal model
the value engine uses (each team's expected goals, Elo-anchored), and the official
WC2026 knockout bracket is simulated through to a champion.

State is just seeds (see SimState): a global seed plus per-group and per-match re-roll
counters. The whole bracket is recomputed deterministically from those seeds + the
live results on every read, so "re-simulate this group" or "re-simulate this match"
re-rolls only that unit and naturally cascades downstream, while everything else stays
put. This is explicitly NOT a betting input — it's a visual, re-rollable prediction.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import FINISHED_STATUSES, Fixture, SimState, TeamGroup, TeamRate
from app.models.bracket import (
    KNOCKOUT_PAIRS,
    R32_TEMPLATE,
    ROUND_NAMES,
    ROUND_OF,
    ROUND_ORDER,
    assign_thirds,
)
from app.models.elo import anchor_goal_split
from app.models.factors import compute_baselines
from app.models.goals import expected_team_goals
from app.services.value_service import _best_team_rate, _team_elo

_FINAL_MATCH = 104
_FALLBACK_LAMBDA = 1.3  # only used if a team has no rate at all (keeps the bracket whole)


# --------------------------------------------------------------------------- #
# Seeded randomness — stable across process restarts (no salted hash()).
# --------------------------------------------------------------------------- #
def _rng(global_seed: int, key: str, reroll: int) -> random.Random:
    digest = hashlib.sha256(f"{global_seed}|{key}|{reroll}".encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _poisson(rng: random.Random, lam: float) -> int:
    """Knuth's Poisson sampler driven by a seeded RNG."""
    if lam <= 0:
        return 0
    target = math.exp(-lam)
    k, p = 0, 1.0
    while True:
        k += 1
        p *= rng.random()
        if p <= target:
            return k - 1


# --------------------------------------------------------------------------- #
# Expected-goals for an arbitrary pairing (knockouts have no fixture row).
# --------------------------------------------------------------------------- #
@dataclass
class _LambdaCache:
    session: Session
    weight: float
    _mu: dict[tuple, float | None] = field(default_factory=dict)

    def _baseline_mu(self, rate: TeamRate) -> float | None:
        key = (rate.source, rate.competition, rate.season)
        if key not in self._mu:
            context = self.session.execute(
                select(TeamRate).where(
                    TeamRate.source == rate.source,
                    TeamRate.competition == rate.competition,
                    TeamRate.season == rate.season,
                )
            ).scalars().all()
            b = compute_baselines(context)
            self._mu[key] = b.goals_mu or b.goals_against
        return self._mu[key]

    def pair(self, a: dict, b: dict) -> tuple[float, float]:
        """Expected goals (lam_a, lam_b) for team a vs team b, neutral venue."""
        ra = _best_team_rate(self.session, a["id"], a["name"])
        rb = _best_team_rate(self.session, b["id"], b["name"])
        if ra is None or rb is None:
            return _FALLBACK_LAMBDA, _FALLBACK_LAMBDA
        mu = self._baseline_mu(ra)
        lam_a = expected_team_goals(ra.goals_for_per90, rb.goals_against_per90, mu)
        lam_b = expected_team_goals(rb.goals_for_per90, ra.goals_against_per90, mu)
        if lam_a is None or lam_b is None:
            return _FALLBACK_LAMBDA, _FALLBACK_LAMBDA
        lam_a, lam_b, _applied = anchor_goal_split(
            lam_a, lam_b,
            _team_elo(self.session, a["name"]), _team_elo(self.session, b["name"]),
            weight=self.weight,
        )
        return lam_a, lam_b


# --------------------------------------------------------------------------- #
# State
# --------------------------------------------------------------------------- #
def _get_state(session: Session) -> SimState:
    state = session.execute(select(SimState).limit(1)).scalar_one_or_none()
    if state is None:
        state = SimState(global_seed=1, group_rerolls="{}", match_rerolls="{}")
        session.add(state)
        session.commit()
    return state


def _loads(s: str | None) -> dict:
    try:
        return json.loads(s) if s else {}
    except (ValueError, TypeError):
        return {}


# --------------------------------------------------------------------------- #
# Group stage
# --------------------------------------------------------------------------- #
def _team_meta(session: Session) -> tuple[dict[str, list[int]], dict[int, dict]]:
    """Return ({group_label: [team_id,...]}, {team_id: {id, name, group}})."""
    season = str(get_settings().worldcup_season)
    rows = session.execute(
        select(TeamGroup).where(TeamGroup.season == season)
    ).scalars().all()
    groups: dict[str, list[int]] = {}
    meta: dict[int, dict] = {}
    for r in rows:
        groups.setdefault(r.group_label, []).append(r.team_id)
        meta[r.team_id] = {"id": r.team_id, "name": r.team_name, "group": r.group_label}
    return groups, meta


def _blank_row(team: dict) -> dict:
    return {
        "team": team["name"], "team_id": team["id"], "group": team["group"],
        "played": 0, "w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0, "gd": 0, "pts": 0,
        "played_real": 0,
    }


def _apply_result(row_h: dict, row_a: dict, gh: int, ga: int, real: bool) -> None:
    for row, gf, gaa in ((row_h, gh, ga), (row_a, ga, gh)):
        row["played"] += 1
        row["gf"] += gf
        row["ga"] += gaa
        row["gd"] = row["gf"] - row["ga"]
        if real:
            row["played_real"] += 1
        if gf > gaa:
            row["w"] += 1
            row["pts"] += 3
        elif gf == gaa:
            row["d"] += 1
            row["pts"] += 1
        else:
            row["l"] += 1


def _rank_key(row: dict) -> tuple:
    return (row["pts"], row["gd"], row["gf"])


def _simulate_groups(
    session: Session, lam: _LambdaCache, state: SimState
) -> tuple[dict[str, list[dict]], dict[str, dict], dict[str, dict], dict[str, dict]]:
    """Compute every group's final standings (real + simulated). Returns
    (standings_by_group, winners, runners, thirds) where the latter three are
    {group_label: standings_row}."""
    groups, meta = _team_meta(session)
    season = get_settings().worldcup_season
    group_rerolls = _loads(state.group_rerolls)

    fixtures = session.execute(
        select(Fixture).where(
            Fixture.league_id == get_settings().worldcup_league_id,
            Fixture.season == season,
        )
    ).scalars().all()

    rows: dict[int, dict] = {tid: _blank_row(m) for tid, m in meta.items()}

    for fx in fixtures:
        h, a = fx.home_team_id, fx.away_team_id
        if h not in rows or a not in rows:
            continue  # not a group-stage WC fixture we have labels for
        label = meta[h]["group"]
        real = fx.status_short in FINISHED_STATUSES and fx.home_goals is not None and fx.away_goals is not None
        if real:
            gh, ga = fx.home_goals, fx.away_goals
        else:
            lam_h, lam_a = lam.pair(meta[h], meta[a])
            rng = _rng(state.global_seed, f"grp:{fx.id}", group_rerolls.get(label, 0))
            gh, ga = _poisson(rng, lam_h), _poisson(rng, lam_a)
        _apply_result(rows[h], rows[a], gh, ga, real)

    standings: dict[str, list[dict]] = {}
    winners: dict[str, dict] = {}
    runners: dict[str, dict] = {}
    thirds: dict[str, dict] = {}
    for label, tids in groups.items():
        table = sorted((rows[t] for t in tids), key=_rank_key, reverse=True)
        for i, row in enumerate(table):
            row["rank"] = i + 1
            row["qualified"] = None
        table[0]["qualified"] = "W"
        table[1]["qualified"] = "R"
        winners[label] = table[0]
        runners[label] = table[1]
        thirds[label] = table[2]
        standings[label] = table
    return standings, winners, runners, thirds


# --------------------------------------------------------------------------- #
# Knockout stage
# --------------------------------------------------------------------------- #
def _decide(
    lam: _LambdaCache, state: SimState, match_no: int, home: dict, away: dict
) -> dict:
    """Simulate one knockout match; a draw is settled on a strength-weighted shootout."""
    match_rerolls = _loads(state.match_rerolls)
    lam_h, lam_a = lam.pair(home, away)
    rng = _rng(state.global_seed, f"ko:{match_no}", match_rerolls.get(str(match_no), 0))
    gh, ga = _poisson(rng, lam_h), _poisson(rng, lam_a)
    pens = False
    if gh > ga:
        win = home
    elif ga > gh:
        win = away
    else:
        pens = True
        p_home = lam_h / (lam_h + lam_a) if (lam_h + lam_a) > 0 else 0.5
        win = home if rng.random() < p_home else away
    return {
        "match_no": match_no,
        "round": ROUND_OF[match_no],
        "round_name": ROUND_NAMES[ROUND_OF[match_no]],
        "home": home["name"], "home_id": home["id"], "home_seed": home.get("seed"),
        "away": away["name"], "away_id": away["id"], "away_seed": away.get("seed"),
        "home_goals": gh, "away_goals": ga,
        "winner": win["name"], "winner_id": win["id"],
        "pens": pens,
    }


def _seed_label(slot: tuple, third_group: str | None) -> str:
    kind = slot[0]
    if kind == "W":
        return f"1{slot[1]}"
    if kind == "R":
        return f"2{slot[1]}"
    return f"3{third_group}" if third_group else "3rd"


def _simulate_knockout(
    session: Session, lam: _LambdaCache, state: SimState,
    winners: dict[str, dict], runners: dict[str, dict], thirds: dict[str, dict],
) -> tuple[list[dict], list[dict], dict | None]:
    """Run the official R32→Final bracket. Returns (matches, thirds_ranking, champion)."""
    # Rank the 12 third-placed teams; the best 8 qualify.
    thirds_ranked = sorted(thirds.values(), key=_rank_key, reverse=True)
    qualifying = thirds_ranked[:8]
    qual_groups = [r["group"] for r in qualifying]
    slot_to_group = assign_thirds(qual_groups)  # {match_no: group_label}

    thirds_ranking = []
    qual_set = {r["group"] for r in qualifying}
    for i, r in enumerate(thirds_ranked):
        thirds_ranking.append({
            "group": r["group"], "team": r["team"],
            "pts": r["pts"], "gd": r["gd"], "gf": r["gf"],
            "rank": i + 1, "qualified": r["group"] in qual_set,
        })

    def team_for_slot(slot: tuple, match_no: int) -> dict:
        kind = slot[0]
        if kind == "W":
            row = winners[slot[1]]
            return {"id": row["team_id"], "name": row["team"], "seed": _seed_label(slot, None)}
        if kind == "R":
            row = runners[slot[1]]
            return {"id": row["team_id"], "name": row["team"], "seed": _seed_label(slot, None)}
        g = slot_to_group.get(match_no)
        row = thirds[g] if g else None
        name = row["team"] if row else "TBD"
        tid = row["team_id"] if row else None
        return {"id": tid, "name": name, "seed": _seed_label(slot, g)}

    results: dict[int, dict] = {}

    # Round of 32 from the official slot template.
    for match_no, s1, s2 in R32_TEMPLATE:
        home = team_for_slot(s1, match_no)
        away = team_for_slot(s2, match_no)
        results[match_no] = _decide(lam, state, match_no, home, away)

    # Later rounds: feed winners forward in match-number order.
    for match_no in sorted(KNOCKOUT_PAIRS):
        f1, f2 = KNOCKOUT_PAIRS[match_no]
        w1, w2 = results[f1], results[f2]
        home = {"id": w1["winner_id"], "name": w1["winner"], "seed": f"W{f1}"}
        away = {"id": w2["winner_id"], "name": w2["winner"], "seed": f"W{f2}"}
        results[match_no] = _decide(lam, state, match_no, home, away)

    final = results[_FINAL_MATCH]
    champion = {"team": final["winner"], "team_id": final["winner_id"]}

    ordered = [results[m] for m in sorted(results, key=lambda m: (ROUND_ORDER.index(ROUND_OF[m]), m))]
    return ordered, thirds_ranking, champion


# --------------------------------------------------------------------------- #
# Public entry points
# --------------------------------------------------------------------------- #
def _unavailable(message: str) -> dict:
    return {
        "available": False, "message": message,
        "groups": [], "knockout": [], "thirds": [], "champion": None,
    }


def get_bracket(session: Session) -> dict:
    """Compute the full predicted bracket from current state + live results."""
    state = _get_state(session)
    # Need the full 12×4 draw before the official bracket can be built; bail honestly
    # on partial/missing group data rather than indexing into a short standings table.
    groups_map, _meta = _team_meta(session)
    if len(groups_map) < 12 or any(len(tids) != 4 for tids in groups_map.values()):
        return _unavailable(
            "Incomplete group draw — run `groups` to ingest all 12 groups (A–L)."
        )
    lam = _LambdaCache(session=session, weight=get_settings().elo_anchor_weight)
    standings, winners, runners, thirds = _simulate_groups(session, lam, state)
    if not standings:
        return _unavailable("No group labels — run `groups` to ingest the draw.")
    matches, thirds_ranking, champion = _simulate_knockout(
        session, lam, state, winners, runners, thirds
    )

    groups_out = []
    for label in sorted(standings):
        table = standings[label]
        total = len(table) * (len(table) - 1) // 2  # round-robin matches (6)
        played_real = sum(r["played_real"] for r in table) // 2
        groups_out.append({
            "label": label,
            "complete": played_real >= total,
            "played_real": played_real,
            "total_matches": total,
            "standings": table,
        })

    return {
        "available": True,
        "global_seed": state.global_seed,
        "groups": groups_out,
        "thirds": thirds_ranking,
        "knockout": matches,
        "champion": champion,
    }


def resimulate_all(session: Session) -> dict:
    """Re-roll the entire bracket: fresh global seed, clear per-unit re-rolls."""
    state = _get_state(session)
    state.global_seed = (state.global_seed or 1) + 1
    state.group_rerolls = "{}"
    state.match_rerolls = "{}"
    session.commit()
    return get_bracket(session)


def resimulate_group(session: Session, label: str) -> dict:
    """Re-roll only the unplayed matches of one group (real results stay locked)."""
    label = label.upper()
    state = _get_state(session)
    rerolls = _loads(state.group_rerolls)
    rerolls[label] = rerolls.get(label, 0) + 1
    state.group_rerolls = json.dumps(rerolls)
    session.commit()
    return get_bracket(session)


def resimulate_match(session: Session, match_no: int) -> dict:
    """Re-roll one knockout match (cascades to the matches it feeds)."""
    state = _get_state(session)
    rerolls = _loads(state.match_rerolls)
    rerolls[str(match_no)] = rerolls.get(str(match_no), 0) + 1
    state.match_rerolls = json.dumps(rerolls)
    session.commit()
    return get_bracket(session)
