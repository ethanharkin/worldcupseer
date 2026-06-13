# worldcupseer

A local, single-user tool for finding value in player and match prop bets for the
**2026 FIFA World Cup**, benchmarked against **Paddy Power**. It produces model
probabilities for the major props, compares them to de-vigged bookmaker odds, and
surfaces +EV selections with readable written explanations.

> **The one rule that matters most: no fabricated numbers.** Every probability
> traces to real ingested data and an explicit model. If the data needed to model a
> prop isn't there, the app shows **insufficient data** — it does not guess. The
> LLM writes language, never numbers.

This runs on your machine, stores data in local SQLite, and uses your own API keys.

---

## Status — all six phases complete

1. **Data layer** — FastAPI + normalised SQLite, ingestion (API-Football,
   The Odds API, FBref/Understat via `soccerdata`, StatsBomb open data) with
   caching, per-source daily request budgets, freshness stamps, gap logging.
2. **Prop models** — `base rate → adjustment factors → Poisson → probability`
   for shots/SoT, anytime/first scorer, assists, corners (team + match), fouls,
   cards. Empirical-Bayes shrinkage toward population baselines. Honest LOO
   backtest (beats the naive base-rate predictor; calibration reported).
3. **Matchup engine** — formation → positional duels → interaction modelling
   that elevates foul/card expectations off the *specific* opponent's rates.
4. **Value layer** — implied prob, de-vig (overround removal), edge, EV,
   conservative fractional-Kelly staking with bankroll/stake caps.
5. **LLM summaries** — Anthropic (default `claude-sonnet-4-6`), language only,
   with a hard no-fabricated-numbers system prompt, DB-backed caching, graceful
   no-key path. Value write-ups, qualitative context, team-news structuring.
6. **Broadcast Terminal UI** — fixtures/matches rail, source-health + freshness
   bar, dense prop board, the signature **Edge Meter** (amber only on real +EV)
   and **Duel Cards**, plus a manual odds → value workbench.

`55` backend unit tests pass. With **no API keys**, StatsBomb open data drives the
whole app end-to-end (matches, duels, model props, value vs hand-entered odds).
Add an `API_FOOTBALL_KEY` for live 2026 fixtures/lineups — the same boards apply.

---

## Data sources & current limits (verified June 2026)

| Source | Role | Free tier | Notes |
|---|---|---|---|
| **API-Football** | Fixtures, lineups, venue, referee | 100 req/day | All endpoints unlocked; paid tiers add volume + history. App caps usage at `API_FOOTBALL_DAILY_BUDGET`. |
| **The Odds API** | Match-market odds (totals, BTTS, corner/card totals) vs Paddy Power | 25 req/day | Paddy Power covered for **match** markets. Soccer **player props** are US-book-centric → entered manually. |
| **FBref / Understat** (`soccerdata`) | Per-90 rates: xG, xA, shots, fouls C/D, cards, possession, corners | Free (scraped) | FBref ~10 req/min; cached to disk, scheduled daily. Understat is club leagues only (no internationals). |
| **StatsBomb open data** | Calibration / backtest event data | Free, no key | Past World Cups etc. Not live. |
| **Anthropic** | Bet write-ups, qualitative context | Pay-as-you-go | Language only; default model `claude-sonnet-4-6`. |

**Paddy Power player props** (anytime scorer, shots, fouls, cards) are not reliably
carried by the odds API, so the model computes the probability and you enter the
Paddy Power price manually (`/api/odds/manual` or `cli.py manual-odds`). The app
de-vigs and shows the edge either way.

---

## Setup

Prereqs: Python 3.12+ and Node 18+.

### Windows (PowerShell)

```powershell
./scripts/setup.ps1      # venv + backend deps + frontend deps, creates .env
# edit .env and add your API keys
./scripts/dev.ps1        # runs backend :8000 + frontend :3000
```

### Git Bash / macOS / Linux (make)

```bash
make setup
cp .env.example .env     # then add your keys
make dev
```

Open http://localhost:3000. The API is at http://127.0.0.1:8000 (docs at `/docs`).

---

## Proving it pulls real data

**No API key needed** — StatsBomb open data proves the full ingest → normalise →
store pipeline immediately:

```bash
cd backend
.venv/Scripts/python.exe cli.py init-db
.venv/Scripts/python.exe cli.py statsbomb-list           # list World Cups available
.venv/Scripts/python.exe cli.py statsbomb-ingest 43 3    # e.g. a men's World Cup
```

**With an API-Football key** (live World Cup fixtures + lineups):

```bash
.venv/Scripts/python.exe cli.py fixtures                 # 1 request: full fixture list
.venv/Scripts/python.exe cli.py lineups-upcoming --hours 72
```

**FBref player/team rates** (free, scraped — be gentle, it caches):

```bash
.venv/Scripts/python.exe cli.py fbref-players --leagues "ENG-Premier League" --seasons 2425
.venv/Scripts/python.exe cli.py fbref-teams   --leagues "ENG-Premier League" --seasons 2425
```

Run `cli.py status` any time to see which sources are configured.

---

## Tests

```bash
cd backend && .venv/Scripts/python.exe -m pytest
```

Phase 1 tests cover the data-integrity helpers (missing data → `None`, never `0`),
per-90 derivation, and freshness/confidence banding.

---

## Project layout

```
backend/
  app/
    config.py            # env-driven settings (no hard-coded keys)
    db/                  # SQLAlchemy models + engine (SQLite, fetched_at on every row)
    ingestion/           # one module per source + http client, budget, logging, utils
    services/freshness.py# freshness + confidence-from-sample
    api/                 # FastAPI routes + response schemas
    main.py              # app entrypoint
  cli.py                 # typer ingestion CLI
  tests/
frontend/
  src/app/               # Next.js App Router pages + global styles (design tokens)
  src/components/         # SourceBar, FixtureRail, RatesPanel, EdgeMeter (signature)
  src/lib/               # typed API client + formatters
scripts/                 # setup.ps1 / dev.ps1 (Windows one-command startup)
data/                    # local SQLite lives here (gitignored)
```

---

## Honesty guardrails (by design)

- Every ingested row carries `fetched_at` + `source`; the UI shows freshness.
- Rates carry sample size (matches/minutes) → a confidence band on every number.
- Missing source values are stored `NULL`, surfaced as "insufficient data" — never 0.
- Daily request budgets stop us blowing free-tier caps; stops are logged, not silent.
- The LLM is given the model's real numbers as context and writes around them.
