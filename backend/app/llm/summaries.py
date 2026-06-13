"""Prompt builders for LLM language tasks.

Each function assembles a DATA block containing ONLY real numbers produced by the
models, pairs it with a system prompt that forbids inventing any number, and
returns the (cached) generated prose. If the LLM is unavailable, returns None and
the UI shows the structured numbers without a write-up.
"""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.llm.client import get_or_generate
from app.models.base import PropProbability
from app.models.value import ValueAssessment

# ─────────────────────────────────────────────────────────────────────────────
# System prompts — the no-fabrication guarantee lives here.
# ─────────────────────────────────────────────────────────────────────────────

_SYSTEM_VALUE = (
    "You are a football betting analyst writing for one expert user who stakes real "
    "money on these outputs.\n\n"
    "ABSOLUTE RULE: every number you mention — probabilities, odds, edges, rates, "
    "minutes, percentages — MUST appear verbatim in the DATA block in the user "
    "message. You may round a provided number for readability. You must NOT invent, "
    "estimate, extrapolate, or compute any number that is not in the DATA block, and "
    "you must NOT add statistics from your own knowledge. If a point would need a "
    "number that isn't provided, omit the point. Never predict a scoreline.\n\n"
    "Write 3-5 sentences of plain English. Lead with the edge and what drives it "
    "(the key rate and the matchup or context). State the confidence and any caveat "
    "(small sample, stale data, rotation risk, vig not removed) honestly. No hype, "
    "no emojis, no clichés. This is decision support; the user decides."
)

_SYSTEM_CONTEXT = (
    "You are a football tactical analyst. Using ONLY the structured data in the "
    "user message, write 2-4 sentences of qualitative context about how the "
    "matchup is likely to play out (style, where the duels matter). Do NOT state "
    "any numeric statistic, probability, or rate that is not in the data block. Do "
    "not predict a scoreline. No emojis."
)

_SYSTEM_INJURY = (
    "You convert free-text team news into structured betting factors. Output ONLY a "
    "JSON object, no prose. Schema: {\"factors\": [{\"player\": str, \"status\": "
    "\"out\"|\"doubtful\"|\"fit\"|\"benched\"|\"unknown\", \"minutes_multiplier\": "
    "number between 0 and 1, \"note\": str}]}. Base every field strictly on the "
    "supplied text — do not invent players or statuses not implied by it. Use "
    "minutes_multiplier 0.0 for ruled out, ~0.3 for doubtful/likely bench, 1.0 for "
    "confirmed starter; if unclear use 0.5 and status \"unknown\"."
)


def _fmt(label: str, value, suffix: str = "") -> str | None:
    if value is None:
        return None
    return f"- {label}: {value}{suffix}"


def _value_data_block(a: ValueAssessment, prop: PropProbability | None) -> str:
    lines: list[str] = ["DATA (use only these numbers):"]
    lines.append(f"- market: {a.market}")
    lines.append(f"- selection: {a.selection}")
    for ln in (
        _fmt("line", a.line),
        _fmt("model probability", f"{a.model_probability:.3f}"),
        _fmt("bookmaker (Paddy Power) decimal odds", a.decimal_odds),
        _fmt("implied probability", f"{a.implied_probability:.3f}"),
        _fmt("fair (de-vigged) probability" if a.devigged else "fair probability (single-sided, vig NOT removed)",
             f"{a.fair_probability:.3f}"),
        _fmt("overround", f"{a.overround:.3f}" if a.overround is not None else None),
        _fmt("edge (model minus fair, probability points)", f"{a.edge:+.3f}"),
        _fmt("expected value per unit stake", f"{a.ev_per_unit:+.3f}"),
        _fmt("is value (+EV)", a.is_value),
        _fmt("confidence", a.confidence),
        _fmt("suggested stake (fractional Kelly)", a.suggested_stake),
    ):
        if ln:
            lines.append(ln)

    if prop is not None:
        if prop.base_rate is not None:
            lines.append(f"- base per-90 rate: {prop.base_rate}")
        if prop.expected is not None:
            lines.append(f"- model expected count (Poisson mean): {prop.expected}")
        if prop.sample_matches is not None:
            lines.append(f"- sample matches: {prop.sample_matches}")
        if prop.sample_minutes is not None:
            lines.append(f"- sample minutes: {prop.sample_minutes}")
        for f in prop.factors:
            state = "applied" if f.applied else "NOT applied"
            lines.append(f"- factor {f.name} = {f.value} ({state}: {f.basis})")
        for note in prop.notes:
            lines.append(f"- note: {note}")
    for note in a.notes:
        lines.append(f"- note: {note}")
    return "\n".join(lines)


def summarize_value(
    session: Session,
    assessment: ValueAssessment,
    prop: PropProbability | None = None,
    *,
    force: bool = False,
) -> str | None:
    """Write-up explaining why a flagged value bet exists. None if LLM unavailable."""
    user = _value_data_block(assessment, prop)
    return get_or_generate(
        session, kind="value_summary", system=_SYSTEM_VALUE, user=user,
        max_tokens=400, force=force,
    )


def summarize_context(
    session: Session, *, structured: dict, force: bool = False
) -> str | None:
    """Qualitative matchup context from a structured data dict."""
    user = "DATA (use only these facts):\n" + json.dumps(structured, indent=2)
    return get_or_generate(
        session, kind="context", system=_SYSTEM_CONTEXT, user=user,
        max_tokens=300, force=force,
    )


def structure_injury_text(
    session: Session, free_text: str, *, force: bool = False
) -> dict | None:
    """Turn pasted team-news text into structured minutes/availability factors.

    Returns a parsed dict, or None if LLM unavailable / output unparseable.
    """
    raw = get_or_generate(
        session, kind="injury_factors", system=_SYSTEM_INJURY,
        user=f"TEAM NEWS:\n{free_text}", max_tokens=500, force=force,
    )
    if raw is None:
        return None
    raw = raw.strip()
    # Tolerate code fences the model may add.
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None
