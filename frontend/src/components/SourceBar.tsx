import type { SourceHealth } from "@/lib/api";

/** Top status strip: per-source health + freshness. Honesty is always on screen. */
export function SourceBar({ sources }: { sources: SourceHealth[] }) {
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-1 border-b rule px-4 py-2 text-xs font-mono">
      {sources.map((s) => {
        const ok = s.key_configured;
        const status = s.last_status ?? "—";
        const statusColor =
          status === "ok"
            ? "text-text"
            : status === "error"
              ? "text-negative"
              : "text-muted";
        return (
          <div key={s.source} className="flex items-center gap-2">
            <span
              className={`inline-block h-2 w-2 rounded-full ${
                ok ? "bg-signal" : "bg-line"
              }`}
              aria-hidden
            />
            <span className="text-muted uppercase tracking-wide">{s.source}</span>
            <span className={statusColor}>{status}</span>
            <span className="text-muted">rows {s.rows_total}</span>
            {s.daily_budget !== null && (
              <span className="text-muted">
                {s.requests_today}/{s.daily_budget} today
              </span>
            )}
            {!ok && <span className="text-muted">[no key]</span>}
          </div>
        );
      })}
    </div>
  );
}
