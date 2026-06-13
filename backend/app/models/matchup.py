"""Matchup engine: probable positional duels and their interaction effects.

This is the differentiating layer. Instead of pricing a player's fouls/cards off
his solo rate and a *team-average* opponent, we map the specific positional duel
(e.g. home left-back ↔ away right-winger) and model the interaction: a defender
who fouls a lot, up against a winger who draws a lot of fouls, has an expected
foul/card count above either player's solo baseline.

Mechanically, the duel replaces the team-level opponent factor with a duel-level
one derived from the *specific opponent's* foul-drawing rate (relative to the
population). Everything is still data-driven: no duel rate is invented, and where
a player's rate is missing the duel is flagged rather than guessed.

Lineups come from grid/position data (API-Football grid or StatsBomb position
names). Position parsing is conservative; an unrecognised position maps to a
central midfielder (the least-committal assignment) and is noted.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from app.models.base import (
    AdjustmentFactor,
    PropProbability,
    derive_confidence,
    insufficient,
)
from app.models.context import MatchSetup, PlayerForm
from app.models.distributions import poisson_at_least_one, poisson_over
from app.models.factors import minutes_factor, venue_factor
from app.models.shrinkage import PlayerBaselines

# Duel interaction multiplier clamp (small samples shouldn't swing it wildly).
DUEL_FACTOR_MIN = 0.6
DUEL_FACTOR_MAX = 1.7


class Line(str, Enum):
    GK = "GK"
    DEF = "DEF"
    MID = "MID"
    FWD = "FWD"


class Flank(str, Enum):
    LEFT = "LEFT"
    CENTER = "CENTER"
    RIGHT = "RIGHT"


def _mirror(flank: Flank) -> Flank:
    if flank == Flank.LEFT:
        return Flank.RIGHT
    if flank == Flank.RIGHT:
        return Flank.LEFT
    return Flank.CENTER


@dataclass
class PlayerSlot:
    name: str
    position: str  # raw position string (StatsBomb name or API-Football pos)
    line: Line = Line.MID
    flank: Flank = Flank.CENTER
    recognised: bool = True


@dataclass
class Duel:
    kind: str  # "wide", "central-attack", "central-mid"
    defender: PlayerSlot
    attacker: PlayerSlot
    defender_team: str
    attacker_team: str
    basis: str = ""


def normalize_position(position: str) -> tuple[Line, Flank, bool]:
    """Map a raw position string to (line, flank, recognised)."""
    if not position:
        return Line.MID, Flank.CENTER, False
    p = position.lower()
    flank = Flank.LEFT if "left" in p else Flank.RIGHT if "right" in p else Flank.CENTER

    recognised = True
    if "goalkeeper" in p or p == "g":
        line = Line.GK
    elif "back" in p or p == "d":  # full back, wing back, centre back
        line = Line.DEF
    elif "wing" in p:  # winger (wing-backs already caught by 'back' above)
        line = Line.FWD
    elif "forward" in p or "striker" in p or p == "f":
        line = Line.FWD
    elif "midfield" in p or p == "m":
        line = Line.MID
    else:
        line, recognised = Line.MID, False
    return line, flank, recognised


def to_slots(lineup: list[tuple[str, str]]) -> list[PlayerSlot]:
    """Build PlayerSlots from (name, position) pairs."""
    slots = []
    for name, pos in lineup:
        line, flank, ok = normalize_position(pos)
        slots.append(PlayerSlot(name=name, position=pos, line=line, flank=flank, recognised=ok))
    return slots


def _find_defender(defs: list[PlayerSlot], flank: Flank) -> PlayerSlot | None:
    same = [d for d in defs if d.flank == flank]
    if same:
        return same[0]
    return defs[0] if defs else None


def build_duels(
    home_lineup: list[tuple[str, str]],
    away_lineup: list[tuple[str, str]],
    *,
    home_team: str = "Home",
    away_team: str = "Away",
) -> list[Duel]:
    """Map probable positional duels between two starting XIs.

    Wide attackers duel the opposing full-back on the mirrored flank (a left winger
    attacks down their left, against the opponent's right-side defender). Central
    forwards duel central defenders; central midfielders duel each other.
    """
    home = to_slots(home_lineup)
    away = to_slots(away_lineup)
    duels: list[Duel] = []

    def wide_duels(attackers_team, defenders_team, att_label, def_label):
        defs = [s for s in defenders_team if s.line == Line.DEF]
        for att in attackers_team:
            if att.line in (Line.FWD, Line.MID) and att.flank in (Flank.LEFT, Flank.RIGHT):
                defender = _find_defender(
                    [d for d in defs if d.flank == _mirror(att.flank)] or defs,
                    _mirror(att.flank),
                )
                if defender is None:
                    continue
                duels.append(
                    Duel(
                        kind="wide",
                        defender=defender,
                        attacker=att,
                        defender_team=def_label,
                        attacker_team=att_label,
                        basis=f"{att.position} vs {defender.position}",
                    )
                )

    wide_duels(away, home, away_team, home_team)
    wide_duels(home, away, home_team, away_team)

    # Central attacking duels: each central forward vs a central defender.
    def central_attack(attackers_team, defenders_team, att_label, def_label):
        cbs = [s for s in defenders_team if s.line == Line.DEF and s.flank == Flank.CENTER]
        if not cbs:
            cbs = [s for s in defenders_team if s.line == Line.DEF]
        fwds = [s for s in attackers_team if s.line == Line.FWD and s.flank == Flank.CENTER]
        for i, fw in enumerate(fwds):
            if not cbs:
                break
            cb = cbs[i % len(cbs)]
            duels.append(
                Duel(
                    kind="central-attack",
                    defender=cb,
                    attacker=fw,
                    defender_team=def_label,
                    attacker_team=att_label,
                    basis=f"{fw.position} vs {cb.position}",
                )
            )

    central_attack(away, home, away_team, home_team)
    central_attack(home, away, home_team, away_team)

    # Central midfield duel (one representative pairing) — frequent foul zone.
    h_cm = [s for s in home if s.line == Line.MID and s.flank == Flank.CENTER]
    a_cm = [s for s in away if s.line == Line.MID and s.flank == Flank.CENTER]
    if h_cm and a_cm:
        duels.append(
            Duel(
                kind="central-mid",
                defender=h_cm[0],
                attacker=a_cm[0],
                defender_team=home_team,
                attacker_team=away_team,
                basis=f"{h_cm[0].position} vs {a_cm[0].position}",
            )
        )

    return duels


# ─────────────────────────────────────────────────────────────────────────────
# Duel interaction modelling — the elevation effect.
# ─────────────────────────────────────────────────────────────────────────────


def duel_opponent_factor(
    attacker_fouls_drawn_per90: float | None, baseline_fouls_drawn: float | None
) -> AdjustmentFactor:
    """How much the specific attacker's foul-drawing lifts the defender's fouls.

    Replaces the team-average opponent factor with this duel-specific one. Neutral
    and flagged when either rate is missing.
    """
    if (
        attacker_fouls_drawn_per90 is None
        or baseline_fouls_drawn is None
        or baseline_fouls_drawn <= 0
    ):
        return AdjustmentFactor(
            name="duel", value=1.0, applied=False,
            basis="duel opponent foul-drawing unavailable — held neutral",
        )
    raw = attacker_fouls_drawn_per90 / baseline_fouls_drawn
    val = max(DUEL_FACTOR_MIN, min(DUEL_FACTOR_MAX, raw))
    extra = "" if val == raw else f" (clamped from {raw:.2f})"
    return AdjustmentFactor(
        name="duel", value=round(val, 4), applied=True,
        basis=f"opp draws {attacker_fouls_drawn_per90:.2f} fouls/90 vs avg "
        f"{baseline_fouls_drawn:.2f}{extra}",
    )


@dataclass
class DuelResult:
    duel: Duel
    defender_fouls: PropProbability
    defender_card: PropProbability
    solo_fouls_expected: float | None
    duel_fouls_expected: float | None
    defender_fouls_committed_per90: float | None
    attacker_fouls_drawn_per90: float | None
    elevation: float | None  # duel_expected / solo_expected - 1


def model_duel(
    defender: PlayerForm,
    attacker: PlayerForm,
    baselines: PlayerBaselines,
    setup: MatchSetup,
    duel: Duel,
    *,
    foul_line: float = 0.5,
) -> DuelResult:
    """Compute the duel-elevated foul and card expectations for the defender."""
    baseline_fd = baselines.get("fouls_drawn_per90")
    df = duel_opponent_factor(attacker.fouls_drawn_per90, baseline_fd)
    mf = minutes_factor(setup.expected_minutes, confirmed=setup.minutes_confirmed)
    vf = venue_factor(setup.neutral, setup.is_home)

    # Fouls committed by the defender, elevated by the duel.
    if defender.fouls_committed_per90 is None or not mf.applied:
        reason = (
            "no fouls-committed rate" if defender.fouls_committed_per90 is None
            else "no expected minutes"
        )
        fouls_prop = insufficient(
            "duel_player_fouls", defender.name, reason, line=foul_line,
            sample_matches=defender.matches, sample_minutes=defender.minutes,
        )
        solo_exp = duel_exp = None
        elevation = None
    else:
        solo_exp = defender.fouls_committed_per90 * mf.value
        duel_exp = solo_exp * df.value * vf.value
        prob = poisson_over(foul_line, duel_exp)
        fouls_prop = PropProbability(
            market="duel_player_fouls",
            selection=defender.name,
            line=foul_line,
            probability=round(prob, 4),
            expected=round(duel_exp, 3),
            base_rate=defender.fouls_committed_per90,
            factors=[mf, df, vf],
            sample_matches=defender.matches,
            sample_minutes=defender.minutes,
            confidence=derive_confidence(
                defender.matches, defender.minutes, [mf, df, vf], stale=defender.stale
            ),
        )
        elevation = (df.value * vf.value) - 1.0
        fouls_prop.add_note(
            f"duel elevation {elevation:+.0%} vs solo baseline "
            f"({solo_exp:.2f} -> {duel_exp:.2f} expected fouls)"
        )
        for f in (mf, df, vf):
            if not f.applied:
                fouls_prop.add_note(f"factor '{f.name}' not applied: {f.basis}")

    # Card probability, elevated by the same duel factor (more fouls -> more cards).
    if defender.yellow_per90 is None or not mf.applied:
        card_prop = insufficient(
            "duel_player_card", defender.name,
            "no card rate" if defender.yellow_per90 is None else "no expected minutes",
            sample_matches=defender.matches, sample_minutes=defender.minutes,
        )
    else:
        card_lam = defender.yellow_per90 * mf.value * df.value
        card_prop = PropProbability(
            market="duel_player_card",
            selection=defender.name,
            probability=round(poisson_at_least_one(card_lam), 4),
            expected=round(card_lam, 3),
            base_rate=defender.yellow_per90,
            factors=[mf, df],
            sample_matches=defender.matches,
            sample_minutes=defender.minutes,
            confidence=derive_confidence(
                defender.matches, defender.minutes, [mf, df], stale=defender.stale
            ),
        )
        rf = AdjustmentFactor("referee", 1.0, False, "no referee data — held neutral")
        card_prop.factors.append(rf)
        card_prop.add_note(f"factor 'referee' not applied: {rf.basis}")

    return DuelResult(
        duel=duel,
        defender_fouls=fouls_prop,
        defender_card=card_prop,
        solo_fouls_expected=round(solo_exp, 3) if solo_exp is not None else None,
        duel_fouls_expected=round(duel_exp, 3) if duel_exp is not None else None,
        defender_fouls_committed_per90=defender.fouls_committed_per90,
        attacker_fouls_drawn_per90=attacker.fouls_drawn_per90,
        elevation=round(elevation, 4) if elevation is not None else None,
    )
