# CLAUDE.md — worldcupseer

Project context for AI assistants. Read this first on a fresh conversation.

## What this is

A **local, single-user web app** that finds value in player and match prop bets
for the **2026 FIFA World Cup**, benchmarked against **Paddy Power**. It produces
model probabilities for props, compares them to de-vigged bookmaker odds to surface
**+EV** bets, and writes plain-English explanations. It runs on the user's machine,
stores data in local SQLite, and uses the user's own API keys.

### The cardinal rule (do not violate)

**No fabricated numbers.** Every probability traces to real ingested data and an
explicit model. If the data to model a prop isn't there, show **"insufficient
data"** — never guess. Missing source values are stored `NULL`, surfaced as
insufficient, never as `0`. The **LLM is used for language only**, never as the
source of any number; its system prompts forbid inventing figures. The user stakes
real money on these outputs, so silent hallucination is the worst failure.

Every figure carries **data freshness** and a **confidence band** (sample size).

## Stack & layout

- **Backend:** Python 3.14, FastAPI, SQLAlchemy 2.0, SQLite. Lives in `backend/`.
  venv at `backend/.venv`. All data ingestion, modelling, value logic here.
- **Frontend:** Next.js 16 (App Router) + TypeScript + Tailwind, in `frontend/`.
  "Broadcast Terminal" design (dark floodlit palette, condensed display + IBM Plex
  Mono for figures; amber `#E8B23A` reserved for +EV). Talks to the API over REST.
- **LLM:** Anthropic SDK, model from `ANTHROPIC_MODEL` (default `claude-sonnet-4-6`).
- **Config:** everything via `.env` (see `.env.example`); never hard-code keys.

```
backend/app/
  config.py            env settings (relative sqlite path resolves to repo root)
  db/{database,models} SQLite engine + ORM (every row has fetched_at + source)
  ingestion/           one module per source + http client, budget, logging, utils
    api_football.py    fixtures, lineups, team statistics, team FORM (recent results)
    odds_api.py        The Odds API: bulk h2h, windowed per-event, manual entry, de-vig seed
    soccerdata_source  FBref/Understat player + team per-90 rates
    statsbomb_source   StatsBomb open-data minute-accurate rates (calibration + WC2022)
    elo_source.py      World Football Elo (eloratings.net) — cross-confederation anchor
    team_aliases.py    canonical_team_key — cross-source national-team name matching
    budget.py          per-source daily request budgets (api_usage table)
  models/              prop models (pure, tested): distributions, base, factors,
                       context, shots, goals, corners, discipline, matchup, value,
                       match (1X2/BTTS), elo (anchor), shrinkage, calibration
  services/            freshness, props_service, value_service, odds_service, matchup_service
  api/{routes,schemas} REST API
  main.py              FastAPI app
backend/cli.py         Typer CLI — all ingestion + analysis commands
backend/tests/         pytest (63 tests; pure-function + honesty-rule coverage)
frontend/src/
  app/page.tsx         terminal shell: rail (live fixtures / WC2022 toggle) + panels
  components/          SourceBar, FixtureRail, DuelCards, PropBoard, EdgeMeter,
                       OddsPanel, MarketEdges, ModelBoard, BracketView (predicted
                       wallchart — for fun, opened from the header, re-rollable)
  lib/{api,format}     typed API client + formatters
scripts/               setup.ps1 / dev.ps1 (Windows one-command startup);
                       refresh-fixtures.ps1 + schedule-fixtures.ps1 (Task
                       Scheduler job every 30 min: fixtures → wc2026-player-stats
                       → settle-bets; API-Football only, never the free Odds API);
                       capture-closing.ps1 + schedule-closing.ps1 (separate job
                       every 15 min: refresh imminent-game odds + capture closing
                       lines/CLV — this one DOES use the free Odds API, on games
                       inside the look-ahead window only)
data/                  local SQLite (gitignored) — at repo-root/data/worldcupseer.db
```

## Modelling approach

Consistent chain across props: **base rate → adjustment factors → distribution →
probability**, then for value: **decimal odds → implied → de-vig → edge → EV →
fractional Kelly**.

- **Player props** (shots, SoT, anytime/first scorer, assists, fouls, cards):
  Poisson on per-90 rate × expected minutes × opponent factor × venue. Rates from
  StatsBomb/FBref. **Empirical-Bayes shrinkage** (`models/shrinkage.py`) pulls
  small samples toward population baselines. Match by `name_key`.
- **Match markets** (1X2, total goals O/U, BTTS): independent-Poisson on each
  team's expected goals (`models/match.py`, `models/goals.py`), from national-team
  goal rates adjusted by opponent strength. The goals baseline is `Baselines.goals_mu`
  (geometric mean of avg goals-for/against) — NOT the raw avg goals-against, which is
  biased low when the rate set is a strong subset and inflated every expected-goals
  figure ~40%.
- **Cross-confederation Elo anchor** (`models/elo.py`, `ingestion/elo_source.py`):
  raw goal rates are earned against different-strength opponent pools, so a team that
  scored freely vs weak confederation rivals looks too strong. The World Football Elo
  (eloratings.net, `team_elo` table) corrects the **split** of expected goals between
  the two teams — `λ ← (1−w)·λ_raw + w·(total·elo_share)`, weight `ELO_ANCHOR_WEIGHT`
  (default 0.5) — preserving the total (the totals market sets that on its own axis).
  Missing either team's Elo → anchor skipped, noted honestly, never guessed.
- **Player-rate source priority** (`props_service.best_player_rate`): **live WC2026
  form is the most direct evidence**, so once a player has ~a full match of WC2026
  minutes (`_WC2026_MIN_MINUTES`) the `wc2026` source (aggregated from
  `player_match_stats` by `wc2026-player-stats`) overrides club/qualifier rates;
  below that it falls back, and thin samples are still shrunk + confidence-flagged.
  Player-prop bets auto-settle from these real per-fixture lines.
- **National-team rates** (`value_service._best_team_rate`): prefers the freshest
  source with enough sample — **`api-football-form`** (recent results, opponent-
  adjusted) > `api-football` (current season stats) > `statsbomb` (WC2022 floor).
- **Form & opponent strength**: `team-form` fits opponent-adjusted attack/defence
  from recent results across all competitions, **recency- AND competition-weighted**
  (WC finals 1.6× / continental 1.4× / qualifiers 1.3× / Nations League 1.2× /
  friendlies 0.5×). Player **expected minutes** come from the player's NATIONAL role
  (avg min/appearance in qualifiers via `wcq-player-stats`), not club minutes — a
  club squad player can be a national starter and vice versa.
- **Matchup engine** (`models/matchup.py`): formation → positional duels → foul/card
  elevation off the *specific* opponent's foul-drawing rate (Duel Cards).
- **Calibration** (`models/calibration.py`): leave-one-match-out backtest vs real
  StatsBomb outcomes; reported honestly (beats the naive base-rate predictor).

## Data sources & limits (verified June 2026)

- **API-Football** (`v3.football.api-sports.io`, direct host → paths are bare
  `/fixtures`, NOT `/v3/...`; RapidAPI host needs `/v3`). **PAID plan** (free tier
  capped at seasons 2022–2024; live 2026 needs paid). Budget guard
  `API_FOOTBALL_DAILY_BUDGET`.
- **The Odds API**: `/sports` and `/events` are FREE; odds calls cost `markets ×
  regions` credits. Bulk `/odds` serves only **h2h** for the WC. Richer markets
  (totals, btts) via **windowed per-event** calls (see `event-odds` /
  `refresh-today`). Free tier ~500/month; `ODDS_API_DAILY_BUDGET` is a local guard.
  Paddy Power player props are NOT carried → entered manually.
- **FBref** via `soccerdata` (free, scraped, slow). Available leagues: Big-5
  (combined + individual), Serie A, and internationals (INT-World Cup,
  INT-European Championship). The free big-5 tables expose goals/shots/SoT/fouls/
  cards but **not xG**. xG/xA come from **Understat** (`understat-players`, the
  xG-native source) and are **backfilled per player** when the primary rate lacks
  them (prefer Understat current season > StatsBomb 2022); the scorer model uses
  realised goals/90 only when no xG exists anywhere. National-team players are
  covered via the international competitions (club leagues beyond big-5 need custom
  soccerdata config).
- **StatsBomb** open data (free, no key) — WC2022 player + team rates, calibration.
- **World Football Elo** (`eloratings.net`, free, no key) — two static TSV files
  (`/World.tsv` ratings, `/en.teams.tsv` code→name); 244 national teams into
  `team_elo`. The cross-confederation strength anchor. `ELO_DAILY_BUDGET` local guard.

## How to run

Servers are usually started directly (no PowerShell policy change needed):
`cd backend && .venv/Scripts/python.exe -m uvicorn app.main:app --port 8000`
(~15–20s startup — heavy scraper imports; the server has NO `--reload`, so restart
after backend code changes) and `cd frontend && npm run dev` (hot-reloads).
Then open http://localhost:3000. Windows one-shot: `scripts/dev.ps1` (run via
`powershell -ExecutionPolicy Bypass -File .\scripts\dev.ps1`; needs `.env`).

Tests: `cd backend && .venv/Scripts/python.exe -m pytest`.

## Deployment (optional — for remote/holiday access)

The app also runs on a small always-on VPS via Docker so it's reachable away from
the dev machine. Full runbook in **`DEPLOY.md`**; public repo at
`github.com/ethanharkin/worldcupseer`.

- **Stack:** `docker-compose.yml` runs three services — `backend` (FastAPI,
  internal only), `scheduler` (same image, runs the refresh jobs every ~15 min via
  a dependency-free shell loop `deploy/scheduler-loop.sh` over `deploy/*.sh`, which
  mirror the Windows Task Scheduler jobs — supercronic was dropped after it crashed
  as PID 1 in-container), and `frontend` (Next.js, the only published port, bound to
  `127.0.0.1`). SQLite lives on a host bind mount (`./data`); secrets come from a
  host `.env` (never imaged). **Tailscale** (`tailscale serve`) is the only way in
  — no public exposure, no domain, no in-app auth.
- **Single origin, no CORS:** the frontend proxies `/api/*` to the backend via a
  `next.config.mjs` rewrite (server-side), so the browser only ever hits the
  frontend origin. The client uses relative URLs (`NEXT_PUBLIC_API_BASE=""`).
- **GOTCHA (caused a real bug):** Next.js evaluates `rewrites()` at **build time**
  and bakes it into the build — it does NOT re-read the config at runtime. So
  `BACKEND_INTERNAL_URL` must be set in the **build stage** of `frontend/Dockerfile`
  (not just at runtime/compose), or the `/api` proxy bakes empty and every API call
  404s ("backend unreachable" despite a healthy backend).
- **DB/secrets** are gitignored, so on the VPS they're copied across separately
  (`scp` the real `.env` and `data/worldcupseer.db`), not cloned.

## CLI (run from `backend/`)

| Command | Purpose |
|---|---|
| `init-db` / `status` | create schema / show configured sources |
| `fixtures [--season --league]` | ingest World Cup fixtures (API-Football) |
| `team-form [--last N]` | recent form, opponent-adjusted strengths (freshest rates) |
| `groups` | ingest the official group draw (team → Group A–L) from API-Football standings — authoritative labels for the predicted bracket (1 request; the draw is static, so one-time) |
| `team-stats` | current-season team goals/cards (empty until games are played) |
| `squads` | ingest each team's squad (players + positions) for the player board |
| `wcq-player-stats` | WC-qualifier player stats (national-role fouls/shots/goals/cards/minutes) |
| `wc2026-player-stats [--refresh]` | per-player lines for finished WC2026 fixtures → live `wc2026` per-90 rates (most direct form) + data that auto-settles player props |
| `player-stats --league N --season Y` | per-player season stats for any API-Football league |
| `fbref-players --leagues "Big 5 European Leagues Combined" --seasons 2526` | fresh club player rates (fouls C/D, shots, cards) — FBref free tables have NO xG |
| `understat-players` | current-season xG/xA (the xG-native source); backfills xG into the board |
| `elo` | World Football Elo ratings (eloratings.net) — cross-confederation anchor |
| `lineups-upcoming --hours N` | lineups for upcoming games (feeds duels) |
| `odds` | bulk h2h odds for all games (1 credit) |
| `event-odds --hours N --markets totals,btts` | richer markets for games in a window |
| `refresh-today [--hours 18] [--no-with-form]` | **matchday bundle: h2h + per-event window + form + Elo** |
| `devig <fixture_id>` | show de-vigged fair probabilities for stored odds |
| `props --player X [--opponent Y]` | run all player prop models |
| `value --player X --market m --over-odds o [--under-odds u] [--explain]` | model vs price → edge/EV/Kelly (+ LLM write-up) |
| `manual-odds ...` | record a hand-entered Paddy Power price |
| `statsbomb-list` / `statsbomb-ingest <comp> <season>` | calibration data (no key) |
| `calibrate <comp> <season>` | LOO backtest report (cached for the Calibration panel) |
| `settle-bets` | auto-grade open bets from finished fixtures (match score + player lines); no API calls |
| `capture-closing` | snapshot de-vigged closing prices + CLV for logged bets (reads stored odds; no API calls) |
| `duels <statsbomb_match_id>` | positional duel foul/card elevation |

## Key REST endpoints

`/api/status`, `/api/fixtures`, `/api/fixtures/{id}/lineups`,
`/api/fixtures/{id}/odds/devigged`, `/api/fixtures/{id}/value-markets`
(auto h2h + BTTS edges), `/api/fixtures/{id}/model-board` (1X2/totals/BTTS model
+ fair odds), `/api/fixtures/{id}/player-board` (per-team scorer/foul/card
predictions, ranked), `/api/props/player`, `/api/value/player`, `/api/duels/statsbomb`,
`/api/statsbomb/matches`, `/api/rates/search`, `/api/odds/manual`.
`/api/bracket` (predicted wallchart: real group results + simulated rest, then the
official WC2026 knockout bracket simulated to a champion) + `POST
/api/bracket/resimulate[/group/{label}|/match/{match_no}]` to re-roll.

## Current live state & honest caveats

- Phases 1–6 complete; API-Football on a paid plan; ~72 live 2026 fixtures + live
  Paddy Power **h2h** odds ingested; national-team **form** ingested (opponent-adjusted).
- Auto-edged markets: **h2h and BTTS** (both priced + de-vigged). **Totals**: model
  + fair odds shown (Model board), but Paddy Power isn't pricing WC totals via the
  feed yet, so no auto-edge until they do.
- Team-name spelling differs across feeds; `team_aliases.canonical_team_key` handles
  the known cases (Czechia, Türkiye, Congo DR, Cape Verde Islands, USA, etc.).
- Player-prop edges use StatsBomb WC2022 player rates (match by name) + manual Paddy
  Power prop prices (the API doesn't carry them).
- **Known bug:** `lineups-upcoming` (and the lineups endpoint feeding Duel Cards)
  raises a SQLite `FOREIGN KEY` IntegrityError when it hits odds-seeded synthetic
  fixtures (**negative** ids) — those are bare stubs with no real team/player rows
  for a lineup FK to point at. Lineups aren't required for odds/value/closing, so
  it's left unfixed; fix by skipping negative-id fixtures (or seeding the FK targets)
  before using Duel Cards on live data.
- Conventions: per-90 rates; `name_key`/`canonical_team_key` for joins; synthetic
  **negative** fixture/team ids are odds-seeded, **positive** are API-Football.
  After backend code changes, restart uvicorn. Commit messages end with the
  Co-Authored-By trailer.

## Conventions for working here

- Favour clear, typed, testable Python over cleverness. Keep the no-fabrication
  rule and freshness/confidence surfacing in everything.
- New ingestion: stamp `fetched_at` + `source`, respect daily budgets, log gaps.
- New models: pure functions with unit tests; return "insufficient" rather than guess.
- Check in with the user after each significant phase.
