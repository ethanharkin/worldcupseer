import type { Freshness } from "./api";

export function fmtKickoff(iso: string | null): string {
  if (!iso) return "TBD";
  const d = new Date(iso);
  return d.toLocaleString(undefined, {
    weekday: "short",
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function fmtNum(n: number | null, dp = 2): string {
  if (n === null || n === undefined) return "—";
  return n.toFixed(dp);
}

/**
 * Decimal odds → traditional fractional odds (e.g. 1.25 → "1/4", 2.40 → "7/5").
 * Fractional odds express profit/stake, so the fraction approximates (decimal − 1).
 * Uses continued-fraction convergents to land on the simplest clean fraction
 * rather than an ugly large-denominator one. Returns "—" for invalid odds.
 */
export function toFraction(decimal: number | null, maxDen = 50): string {
  if (decimal === null || decimal === undefined || decimal <= 1) return "—";
  const x = decimal - 1;
  let h0 = 0,
    h1 = 1,
    k0 = 1,
    k1 = 0,
    b = x;
  for (let i = 0; i < 20; i++) {
    const a = Math.floor(b);
    const h2 = a * h1 + h0;
    const k2 = a * k1 + k0;
    if (k2 > maxDen) break;
    h0 = h1;
    h1 = h2;
    k0 = k1;
    k1 = k2;
    const frac = b - a;
    if (frac < 1e-9) break;
    b = 1 / frac;
  }
  return `${h1}/${k1}`;
}

/** Decimal odds with the fractional equivalent appended, e.g. "2.40 (7/5)". */
export function fmtOdds(decimal: number | null, dp = 2): string {
  if (decimal === null || decimal === undefined) return "—";
  return `${decimal.toFixed(dp)} (${toFraction(decimal)})`;
}

/** Parse an ISO timestamp as UTC even when it lacks a timezone suffix (the API
 *  serializes kickoff_utc as "2026-06-14T23:00:00", which JS would treat as local). */
function parseUtcMs(iso: string | null): number {
  if (!iso) return NaN;
  const hasTz = /[zZ]|[+-]\d\d:?\d\d$/.test(iso);
  return new Date(hasTz ? iso : iso + "Z").getTime();
}

/** Match status for the rail. When kickoff has clearly passed but the stored
 *  status is still "NS" (not started), the data is stale or the feed lags — so we
 *  flag it as uncertain rather than asserting a wrong "not started". */
export function displayStatus(
  statusShort: string | null,
  kickoffIso: string | null,
): { text: string; stale: boolean } {
  const s = statusShort ?? "";
  if (s === "NS") {
    const ko = parseUtcMs(kickoffIso);
    if (!Number.isNaN(ko) && Date.now() > ko) {
      return { text: "NS?", stale: true };
    }
  }
  return { text: s, stale: false };
}

/** Tailwind text class for a freshness badge. */
export function freshnessClass(f: Freshness): string {
  if (f.label === "unknown") return "text-muted";
  return f.is_stale ? "text-negative" : "text-muted";
}

export function confidenceClass(c: string): string {
  switch (c) {
    case "high":
      return "text-text";
    case "medium":
      return "text-muted";
    case "low":
      return "text-negative";
    default:
      return "text-muted";
  }
}
