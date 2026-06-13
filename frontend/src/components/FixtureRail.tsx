"use client";

import type { Fixture } from "@/lib/api";
import { fmtKickoff } from "@/lib/format";

export function FixtureRail({
  fixtures,
  selectedId,
  onSelect,
}: {
  fixtures: Fixture[];
  selectedId: number | null;
  onSelect: (id: number) => void;
}) {
  if (fixtures.length === 0) {
    return (
      <div className="p-4 text-sm text-muted">
        <p className="font-display text-base text-text">No fixtures yet</p>
        <p className="mt-2 leading-relaxed">
          Run{" "}
          <code className="font-mono text-signal">python cli.py fixtures</code> with
          an API-Football key set, or load calibration data with{" "}
          <code className="font-mono text-signal">python cli.py statsbomb-ingest</code>.
        </p>
      </div>
    );
  }

  return (
    <ul className="divide-y rule">
      {fixtures.map((fx) => {
        const selected = fx.id === selectedId;
        return (
          <li key={fx.id}>
            <button
              onClick={() => onSelect(fx.id)}
              className={`row-hover block w-full px-4 py-3 text-left ${
                selected ? "bg-surface" : ""
              }`}
            >
              <div className="flex items-baseline justify-between gap-2">
                <span className="font-display text-sm font-semibold text-text">
                  {fx.home_team?.name ?? "TBD"}
                  <span className="px-1 text-muted">v</span>
                  {fx.away_team?.name ?? "TBD"}
                </span>
                <span className="font-mono text-[11px] text-muted">
                  {fx.status_short ?? ""}
                </span>
              </div>
              <div className="mt-1 flex items-center justify-between font-mono text-[11px] text-muted">
                <span>{fmtKickoff(fx.kickoff_utc)}</span>
                <span>{fx.round ?? ""}</span>
              </div>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
