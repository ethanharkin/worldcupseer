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

async function getJSON<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { cache: "no-store" });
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
};

export { API_BASE };
