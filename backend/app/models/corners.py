"""Corner prop models: team total and match total over/under.

Team expected corners = corners_for_per90 × (match_minutes/90) × opponent_factor,
where opponent_factor reflects how many corners the opponent concedes vs average.
Match total = sum of both teams' expected corners; the sum of two independent
Poissons is Poisson, so match over/under uses Poisson(home+away).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.models.base import AdjustmentFactor, PropProbability, insufficient
from app.models.factors import Baselines, opponent_factor


@dataclass
class TeamCornerForm:
    team_name: str
    corners_for_per90: float | None
    matches: int | None = None
    minutes: int | None = None
    stale: bool = False


def _team_corner_lambda(
    team: TeamCornerForm,
    opp_corners_against_per90: float | None,
    baselines: Baselines,
    match_minutes: float,
) -> tuple[float | None, AdjustmentFactor]:
    if team.corners_for_per90 is None:
        return None, AdjustmentFactor("opponent", 1.0, False, "no team corner rate")
    of = opponent_factor(
        opp_corners_against_per90, baselines.corners_against, label="corners conceded"
    )
    lam = team.corners_for_per90 * (match_minutes / 90.0) * of.value
    return lam, of


def team_corners_prop(
    team: TeamCornerForm,
    opp_corners_against_per90: float | None,
    baselines: Baselines,
    *,
    line: float = 4.5,
    match_minutes: float = 95.0,
) -> PropProbability:
    from app.models.base import derive_confidence
    from app.models.distributions import poisson_over

    market = "team_corners"
    lam, of = _team_corner_lambda(team, opp_corners_against_per90, baselines, match_minutes)
    if lam is None:
        return insufficient(
            market, team.team_name, "no team corners-for rate available",
            line=line, sample_matches=team.matches, sample_minutes=team.minutes,
        )
    prob = poisson_over(line, lam)
    out = PropProbability(
        market=market,
        selection=f"{team.team_name} Over",
        line=line,
        probability=round(prob, 4),
        expected=round(lam, 3),
        base_rate=team.corners_for_per90,
        factors=[of],
        sample_matches=team.matches,
        sample_minutes=team.minutes,
        confidence=derive_confidence(team.matches, team.minutes, [of], stale=team.stale),
    )
    if not of.applied:
        out.add_note(f"factor 'opponent' not applied: {of.basis}")
    return out


def match_corners_prop(
    home: TeamCornerForm,
    away: TeamCornerForm,
    home_opp_corners_against_per90: float | None,
    away_opp_corners_against_per90: float | None,
    baselines: Baselines,
    *,
    line: float = 9.5,
    match_minutes: float = 95.0,
) -> PropProbability:
    from app.models.base import derive_confidence
    from app.models.distributions import poisson_over

    market = "match_corners"
    h_lam, h_of = _team_corner_lambda(home, home_opp_corners_against_per90, baselines, match_minutes)
    a_lam, a_of = _team_corner_lambda(away, away_opp_corners_against_per90, baselines, match_minutes)
    if h_lam is None or a_lam is None:
        return insufficient(
            market, f"{home.team_name} v {away.team_name}",
            "missing a team corners-for rate", line=line,
        )
    lam = h_lam + a_lam
    prob = poisson_over(line, lam)
    matches = min(x for x in [home.matches, away.matches] if x is not None) if (home.matches or away.matches) else None
    out = PropProbability(
        market=market,
        selection="Over",
        line=line,
        probability=round(prob, 4),
        expected=round(lam, 3),
        factors=[h_of, a_of],
        sample_matches=matches,
        confidence=derive_confidence(matches, None, [h_of, a_of],
                                     stale=home.stale or away.stale),
    )
    for of in (h_of, a_of):
        if not of.applied:
            out.add_note(f"factor 'opponent' not applied: {of.basis}")
    return out
