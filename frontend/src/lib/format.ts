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
