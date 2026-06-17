/**
 * Typed client for the worldcupseer FastAPI backend.
 * Types mirror backend/app/api/schemas.py.
 */

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8000";

export interface Freshness {
  fetched_at: string | null;
  age_seconds: number | null;
  label: string;
  is_stale: boolean;
}

export interface Team {
  id: number;
  name: string;
  country: string | null;
  logo_url: string | null;
}

export interface Fixture {
  id: number;
  round: string | null;
  stage: string | null;
  kickoff_utc: string | null;
  status_short: string | null;
  venue_name: string | null;
  venue_city: string | null;
  neutral_venue: boolean;
  referee: string | null;
  home_team: Team | null;
  away_team: Team | null;
  home_goals: number | null;
  away_goals: number | null;
  freshness: Freshness;
}

export interface SourceHealth {
  source: string;
  last_run: string | null;
  last_status: string | null;
  rows_total: number;
  requests_today: number;
  daily_budget: number | null;
  key_configured: boolean;
}

export interface Status {
  app: string;
  version: string;
  database: string;
  sources: SourceHealth[];
}

export interface PlayerRate {
  player_name: string | null;
  team_name: string | null;
  source: string;
  competition: string;
  season: string;
  matches: number | null;
  minutes: number | null;
  goals_per90: number | null;
  assists_per90: number | null;
  xg_per90: number | null;
  xa_per90: number | null;
  shots_per90: number | null;
  sot_per90: number | null;
  key_passes_per90: number | null;
  fouls_committed_per90: number | null;
  fouls_drawn_per90: number | null;
  yellow_per90: number | null;
  red_per90: number | null;
  sot_conversion: number | null;
  confidence: "insufficient" | "low" | "medium" | "high";
  freshness: Freshness;
}

export interface AdjustmentFactor {
  name: string;
  value: number;
  applied: boolean;
  basis: string;
}

export interface Prop {
  market: string;
  selection: string;
  line: number | null;
  probability: number | null;
  expected: number | null;
  base_rate: number | null;
  confidence: "insufficient" | "low" | "medium" | "high";
  sample_matches: number | null;
  sample_minutes: number | null;
  insufficient: boolean;
  factors: AdjustmentFactor[];
  notes: string[];
}

export interface Duel {
  kind: string;
  defender_name: string;
  defender_team: string;
  defender_position: string;
  attacker_name: string;
  attacker_team: string;
  attacker_position: string;
  defender_fouls_committed_per90: number | null;
  attacker_fouls_drawn_per90: number | null;
  solo_fouls_expected: number | null;
  duel_fouls_expected: number | null;
  elevation: number | null;
  foul_line: number | null;
  foul_prob: number | null;
  card_prob: number | null;
  confidence: string;
  insufficient: boolean;
  notes: string[];
}

export interface ValueResult {
  market: string;
  selection: string;
  line: number | null;
  bookmaker: string;
  model_probability: number;
  decimal_odds: number;
  implied_probability: number;
  fair_probability: number;
  devigged: boolean;
  overround: number | null;
  edge: number;
  ev_per_unit: number;
  is_value: boolean;
  full_kelly_fraction: number;
  kelly_multiplier: number;
  suggested_stake: number | null;
  confidence: string;
  notes: string[];
  summary: string | null;
}

export interface BetCreate {
  fixture_id?: number | null;
  scope: "match" | "player";
  market: string;
  selection: string;
  line?: number | null;
  player?: string | null;
  side?: "home" | "away" | null;
  decimal_odds: number;
  stake: number;
  model_probability?: number | null;
  fair_probability?: number | null;
  edge?: number | null;
  ev_per_unit?: number | null;
  confidence?: string | null;
}

export interface Bet {
  id: number;
  created_at: string;
  fixture_id: number | null;
  scope: string;
  market: string;
  selection: string;
  line: number | null;
  player: string | null;
  side: string | null;
  decimal_odds: number;
  stake: number;
  model_probability: number | null;
  fair_probability: number | null;
  edge: number | null;
  ev_per_unit: number | null;
  confidence: string | null;
  status: string;
  settled_at: string | null;
  profit: number | null;
  note: string | null;
  closing_odds: number | null;
  closing_fair_probability: number | null;
  clv: number | null;
}

export interface BetSummary {
  n: number;
  open: number;
  won: number;
  lost: number;
  void: number;
  staked: number;
  profit: number;
  roi: number | null;
  hit_rate: number | null;
  avg_model_prob: number | null;
  avg_edge: number | null;
  avg_clv: number | null;
  clv_n: number;
}

export interface BetLog {
  bets: Bet[];
  summary: BetSummary;
}

export interface CalibrationBucket {
  range: string;
  n: number;
  mean_pred: number;
  observed: number;
}

export interface PropCalibration {
  prop: string;
  n: number;
  base_rate: number | null;
  mean_pred: number | null;
  brier: number | null;
  log_loss: number | null;
  buckets: CalibrationBucket[];
  note: string;
}

export interface LedgerCalibration {
  n: number;
  brier: number | null;
  mean_pred: number | null;
  observed: number | null;
  buckets: CalibrationBucket[];
}

export interface Calibration {
  backtest: {
    created_at: string;
    competition: string;
    season: string;
    props: Record<string, PropCalibration>;
  } | null;
  ledger: LedgerCalibration;
}

export interface DeviggedOutcome {
  selection: string;
  price_decimal: number;
  implied: number;
  fair: number;
}

export interface DeviggedMarket {
  bookmaker: string;
  market: string;
  line: number | null;
  devigged: boolean;
  overround: number | null;
  is_manual: boolean;
  outcomes: DeviggedOutcome[];
}

export interface SavedPrice {
  over_odds: number;
  under_odds: number | null;
  edge: number;
  ev_per_unit: number;
  is_value: boolean;
  fair_probability: number;
  devigged: boolean;
  suggested_stake: number | null;
}

export interface PlayerPropEntry {
  player: string;
  position: string | null;
  probability: number;
  confidence: string;
  line: number | null;
  exp_minutes: number | null;
  minutes_basis: string | null;
  saved: SavedPrice | null;
}

export interface TeamPlayerBoard {
  team: string;
  scorers: PlayerPropEntry[];
  assists: PlayerPropEntry[];
  shots: PlayerPropEntry[];
  sot: PlayerPropEntry[];
  foulers: PlayerPropEntry[];
  cards: PlayerPropEntry[];
}

export interface PlayerBoard {
  fixture_id: number;
  source_note: string;
  home: TeamPlayerBoard;
  away: TeamPlayerBoard;
}

export interface ModelProb {
  market: string;
  selection: string;
  probability: number;
  fair_odds: number | null;
}

export interface ModelBoard {
  home_team: string;
  away_team: string;
  home_xg: number;
  away_xg: number;
  home_elo: number | null;
  away_elo: number | null;
  confidence: string;
  note: string;
  elo_note: string;
  rows: ModelProb[];
}

export interface StatsbombMatch {
  match_id: number;
  home: string;
  away: string;
  stage: string;
}

export interface BracketStanding {
  team: string;
  team_id: number;
  group: string;
  played: number;
  w: number;
  d: number;
  l: number;
  gf: number;
  ga: number;
  gd: number;
  pts: number;
  played_real: number;
  rank: number;
  qualified: "W" | "R" | null;
}

export interface BracketGroup {
  label: string;
  complete: boolean;
  played_real: number;
  total_matches: number;
  standings: BracketStanding[];
}

export interface BracketThird {
  group: string;
  team: string;
  pts: number;
  gd: number;
  gf: number;
  rank: number;
  qualified: boolean;
}

export interface BracketMatch {
  match_no: number;
  round: "R32" | "R16" | "QF" | "SF" | "F";
  round_name: string;
  home: string;
  home_id: number | null;
  home_seed: string | null;
  away: string;
  away_id: number | null;
  away_seed: string | null;
  home_goals: number;
  away_goals: number;
  winner: string;
  winner_id: number | null;
  pens: boolean;
}

export interface Bracket {
  available: boolean;
  message?: string;
  global_seed?: number;
  groups: BracketGroup[];
  thirds: BracketThird[];
  knockout: BracketMatch[];
  champion: { team: string; team_id: number | null } | null;
}

async function getJSON<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { cache: "no-store" });
  if (!res.ok) {
    throw new Error(`${res.status} ${res.statusText} for ${path}`);
  }
  return res.json() as Promise<T>;
}

async function sendJSON<T>(
  path: string,
  method: "POST" | "DELETE",
  body?: unknown,
): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(`${res.status} ${res.statusText} for ${path}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  status: () => getJSON<Status>("/api/status"),
  fixtures: (upcomingOnly = false) =>
    getJSON<Fixture[]>(`/api/fixtures?upcoming_only=${upcomingOnly}`),
  searchRates: (q: string) =>
    getJSON<PlayerRate[]>(`/api/rates/search?q=${encodeURIComponent(q)}`),
  statsbombMatches: () =>
    getJSON<StatsbombMatch[]>("/api/statsbomb/matches"),
  deviggedOdds: (fixtureId: number) =>
    getJSON<DeviggedMarket[]>(`/api/fixtures/${fixtureId}/odds/devigged`),
  fixtureMarkets: (fixtureId: number) =>
    getJSON<ValueResult[]>(`/api/fixtures/${fixtureId}/value-markets`),
  explainMarket: (
    fixtureId: number,
    market: string,
    selection: string,
    line?: number | null,
  ) => {
    const q = new URLSearchParams({ market, selection });
    if (line !== null && line !== undefined) q.set("line", String(line));
    return getJSON<ValueResult>(
      `/api/fixtures/${fixtureId}/value-markets/explain?${q.toString()}`,
    );
  },
  modelBoard: (fixtureId: number) =>
    getJSON<ModelBoard | null>(`/api/fixtures/${fixtureId}/model-board`),
  playerBoard: (fixtureId: number) =>
    getJSON<PlayerBoard | null>(`/api/fixtures/${fixtureId}/player-board`),
  playerValue: (
    fixtureId: number,
    params: {
      player: string;
      side: "home" | "away";
      market: string;
      over_odds: number;
      under_odds?: number | null;
      line?: number | null;
      explain?: boolean;
    },
  ) => {
    const q = new URLSearchParams({
      player: params.player,
      side: params.side,
      market: params.market,
      over_odds: String(params.over_odds),
    });
    if (params.under_odds) q.set("under_odds", String(params.under_odds));
    if (params.line !== null && params.line !== undefined)
      q.set("line", String(params.line));
    if (params.explain) q.set("explain", "true");
    return getJSON<ValueResult>(
      `/api/fixtures/${fixtureId}/player-value?${q.toString()}`,
    );
  },
  duels: (matchId: number) =>
    getJSON<Duel[]>(`/api/duels/statsbomb?match_id=${matchId}`),
  playerProps: (player: string, opponent?: string) => {
    const q = new URLSearchParams({ player });
    if (opponent) q.set("opponent", opponent);
    return getJSON<Prop[]>(`/api/props/player?${q.toString()}`);
  },
  value: (params: {
    player: string;
    market: string;
    over_odds: number;
    under_odds?: number;
    line?: number;
    opponent?: string;
    explain?: boolean;
  }) => {
    const q = new URLSearchParams({
      player: params.player,
      market: params.market,
      over_odds: String(params.over_odds),
    });
    if (params.under_odds) q.set("under_odds", String(params.under_odds));
    if (params.line !== undefined) q.set("line", String(params.line));
    if (params.opponent) q.set("opponent", params.opponent);
    if (params.explain) q.set("explain", "true");
    return getJSON<ValueResult>(`/api/value/player?${q.toString()}`);
  },
  addManualOdds: (body: {
    fixture_id: number;
    market: string;
    selection: string;
    price_decimal: number;
    line?: number | null;
    bookmaker?: string;
  }) => sendJSON<unknown>("/api/odds/manual", "POST", body),
  savePlayerOdds: (
    fixtureId: number,
    body: {
      player: string;
      side: "home" | "away";
      market: string;
      line?: number | null;
      over_odds: number;
      under_odds?: number | null;
    },
  ) => sendJSON<unknown>(`/api/fixtures/${fixtureId}/player-odds`, "POST", body),
  clearPlayerOdds: (
    fixtureId: number,
    params: { player: string; market: string; line?: number | null },
  ) => {
    const q = new URLSearchParams({ player: params.player, market: params.market });
    if (params.line !== null && params.line !== undefined)
      q.set("line", String(params.line));
    return sendJSON<unknown>(
      `/api/fixtures/${fixtureId}/player-odds?${q.toString()}`,
      "DELETE",
    );
  },
  createBet: (body: BetCreate) => sendJSON<Bet>("/api/bets", "POST", body),
  listBets: () => getJSON<BetLog>("/api/bets"),
  settleAuto: () =>
    sendJSON<{ settled: number; skipped: number; open_before: number }>(
      "/api/bets/settle-auto",
      "POST",
    ),
  calibration: () => getJSON<Calibration>("/api/calibration"),
  captureClosing: () =>
    sendJSON<{ captured: number; total: number }>(
      "/api/bets/capture-closing",
      "POST",
    ),
  settleBet: (id: number, result: "won" | "lost" | "void" | "open") =>
    sendJSON<Bet>(`/api/bets/${id}/settle`, "POST", { result }),
  deleteBet: (id: number) =>
    sendJSON<{ deleted: number }>(`/api/bets/${id}`, "DELETE"),
  bracket: () => getJSON<Bracket>("/api/bracket"),
  resimulateBracket: () =>
    sendJSON<Bracket>("/api/bracket/resimulate", "POST"),
  resimulateGroup: (label: string) =>
    sendJSON<Bracket>(`/api/bracket/resimulate/group/${label}`, "POST"),
  resimulateMatch: (matchNo: number) =>
    sendJSON<Bracket>(`/api/bracket/resimulate/match/${matchNo}`, "POST"),
};

export { API_BASE };
