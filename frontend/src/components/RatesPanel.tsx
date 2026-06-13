"use client";

import { useState } from "react";
import { api, type PlayerRate } from "@/lib/api";
import { confidenceClass, fmtNum } from "@/lib/format";

const COLS: { key: keyof PlayerRate; label: string }[] = [
  { key: "shots_per90", label: "Sh/90" },
  { key: "sot_per90", label: "SoT/90" },
  { key: "xg_per90", label: "xG/90" },
  { key: "xa_per90", label: "xA/90" },
  { key: "fouls_committed_per90", label: "FlC/90" },
  { key: "fouls_drawn_per90", label: "FlD/90" },
  { key: "yellow_per90", label: "YC/90" },
];

/** Proves real player rates render, with confidence + source on every row. */
export function RatesPanel() {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<PlayerRate[]>([]);
  const [state, setState] = useState<"idle" | "loading" | "done" | "error">("idle");

  async function search(e: React.FormEvent) {
    e.preventDefault();
    if (q.trim().length < 2) return;
    setState("loading");
    try {
      setRows(await api.searchRates(q.trim()));
      setState("done");
    } catch {
      setState("error");
    }
  }

  return (
    <div>
      <form onSubmit={search} className="mb-3 flex gap-2">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search player rates (e.g. Saka)"
          className="w-full border rule bg-base px-3 py-2 font-mono text-sm text-text placeholder:text-muted"
        />
        <button
          type="submit"
          className="border rule px-4 py-2 font-mono text-sm text-signal row-hover"
        >
          Search
        </button>
      </form>

      {state === "loading" && <p className="text-sm text-muted">Loading…</p>}
      {state === "error" && (
        <p className="text-sm text-negative">
          Backend unreachable. Is the API running on :8000?
        </p>
      )}
      {state === "done" && rows.length === 0 && (
        <p className="text-sm text-muted">
          No rates stored for that name yet. Ingest FBref or StatsBomb data first.
        </p>
      )}

      {rows.length > 0 && (
        <div className="overflow-x-auto border rule">
          <table className="w-full border-collapse font-mono text-xs">
            <thead>
              <tr className="border-b rule text-left text-muted">
                <th className="px-3 py-2 font-medium">Player</th>
                <th className="px-3 py-2 font-medium">Src</th>
                <th className="px-3 py-2 font-medium text-right">Mins</th>
                {COLS.map((c) => (
                  <th key={c.key} className="px-3 py-2 font-medium text-right">
                    {c.label}
                  </th>
                ))}
                <th className="px-3 py-2 font-medium">Conf</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i} className="border-b rule row-hover">
                  <td className="px-3 py-2 text-text">{r.player_name ?? "—"}</td>
                  <td className="px-3 py-2 text-muted">{r.source}</td>
                  <td className="px-3 py-2 text-right text-muted">
                    {r.minutes ?? "—"}
                  </td>
                  {COLS.map((c) => (
                    <td key={c.key} className="px-3 py-2 text-right text-text">
                      {fmtNum(r[c.key] as number | null)}
                    </td>
                  ))}
                  <td className={`px-3 py-2 ${confidenceClass(r.confidence)}`}>
                    {r.confidence}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
