"""FastAPI application entrypoint.

Run locally with:  uvicorn app.main:app --reload  (from the backend/ directory)
or via the repo Makefile / dev script.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.routes import router
from app.config import get_settings
from app.db.database import init_db

logging.basicConfig(level=logging.INFO)

settings = get_settings()

app = FastAPI(
    title="worldcupseer",
    version=__version__,
    description=(
        "Local value-betting analysis for the 2026 World Cup. "
        "Probabilities trace to real data; the LLM writes language, never numbers."
    ),
)

# Local single-user app: allow the Next.js dev origins to call the API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api")


@app.on_event("startup")
def _startup() -> None:
    init_db()


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "version": __version__}
