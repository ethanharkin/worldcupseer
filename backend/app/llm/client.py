"""Thin Anthropic client wrapper + DB-backed cache.

Graceful when ANTHROPIC_API_KEY is unset: `available()` returns False and callers
fall back to showing the structured numbers without prose. The model id comes from
config (default claude-sonnet-4-6 per the project brief).
"""

from __future__ import annotations

import hashlib
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import LlmCache

logger = logging.getLogger("worldcupseer.llm")

try:
    import anthropic

    _SDK = True
except Exception as exc:  # noqa: BLE001
    _SDK = False
    _IMPORT_ERROR = str(exc)
    anthropic = None  # type: ignore


def available() -> bool:
    """True only if the SDK is importable AND a key is configured."""
    return _SDK and get_settings().has_anthropic


def _cache_key(model: str, system: str, user: str) -> str:
    h = hashlib.sha256()
    h.update(model.encode())
    h.update(b"\x00")
    h.update(system.encode())
    h.update(b"\x00")
    h.update(user.encode())
    return h.hexdigest()


def _generate(system: str, user: str, max_tokens: int) -> str:
    settings = get_settings()
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    resp = client.messages.create(
        model=settings.anthropic_model,
        max_tokens=max_tokens,
        system=[
            {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
        ],
        messages=[{"role": "user", "content": user}],
    )
    return "".join(b.text for b in resp.content if b.type == "text").strip()


def get_or_generate(
    session: Session,
    *,
    kind: str,
    system: str,
    user: str,
    max_tokens: int = 700,
    force: bool = False,
) -> str | None:
    """Return a cached response or generate + cache one. None if LLM unavailable.

    `force=True` regenerates even on a cache hit (e.g. after the underlying numbers
    change). Cache key is over (model, system, user), so changing any of those
    naturally produces a fresh entry anyway.
    """
    settings = get_settings()
    key = _cache_key(settings.anthropic_model, system, user)

    if not force:
        hit = session.execute(
            select(LlmCache).where(LlmCache.cache_key == key)
        ).scalar_one_or_none()
        if hit:
            return hit.response

    if not available():
        return None

    try:
        text = _generate(system, user, max_tokens)
    except Exception as exc:  # noqa: BLE001 — never let a write-up failure break the page
        logger.warning("LLM generation failed (%s): %s", kind, exc)
        return None

    existing = session.execute(
        select(LlmCache).where(LlmCache.cache_key == key)
    ).scalar_one_or_none()
    if existing:
        existing.response = text
    else:
        session.add(
            LlmCache(
                cache_key=key,
                kind=kind,
                model=settings.anthropic_model,
                system_prompt=system,
                user_prompt=user,
                response=text,
            )
        )
    session.commit()
    return text
