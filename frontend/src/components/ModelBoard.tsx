"use client";

import { useEffect, useState } from "react";
import { api, type ModelBoard as Board } from "@/lib/api";
import { fmtNum } from "@/lib/format";

/**
 * Model probabilities (+ fair decimal odds) for the main match markets — 1X2,
 * total goals over/under, both-teams-to-score — from the form-based goal model.
 * Lets you compare the model against any Paddy Power price for markets the odds
 * feed doesn't bulk-deliver.
 */
export function ModelBoard({ fixtureId }: { fixtureId: number }) {
  const [board, setBoard] = useState<Board | null>(null);
  const [state, setState] = useState<"loading" | "done" | "error">("loading");

  useEffect(() => {
    let stale = false;
    setState("loading");
    api
      .modelBoard(fixtureId)
      .then((b) => {
        if (stale) return;
        setBoard(b);
        setState("done");
      })
      .catch(() => {
        if (!stale) setState("error");
      });
    return () => {
      stale = true;
    };
  }, [fixtureId]);

  if (state === "loading")
    return <p className="text-sm text-muted">Modelling markets…</p>;
  if (state === "error")
    return <p className="text-sm text-negative">Could not load the model board.</p>;
  if (!board)
    return (
      <p className="text-sm text-muted">
        No model board — needs national-team rates for both teams. Run{" "}
        <code className="font-mono text-signal">cli.py team-form</code>.
      </p>
    );

  const groups = ["match_result", "total_goals", "btts"];
  const labels: Record<string, string> = {
    match_result: "Match result (1X2)",
    total_goals: "Total goals",
    btts: "Both teams to score",
  };

  return (
    <div>
      <p className="mb-2 font-mono text-[11px] text-muted">
        expected goals{" "}
        <span className="text-text">
          {board.home_team} {board.home_xg.toFixed(2)} – {board.away_xg.toFixed(2)}{" "}
          {board.away_team}
        </span>{" "}
        · conf {board.confidence} · {board.note}
      </p>
      <p className="mb-2 font-mono text-[11px] text-muted">
        {board.home_elo != null && board.away_elo != null ? (
          <>
            Elo{" "}
            <span className="text-text">
              {board.home_team} {Math.round(board.home_elo)} ·{" "}
              {board.away_team} {Math.round(board.away_elo)}
            </span>{" "}
            · {board.elo_note}
          </>
        ) : (
          board.elo_note
        )}
      </p>
      <div className="grid gap-3 md:grid-cols-3">
        {groups.map((g) => (
          <div key={g} className="border rule">
            <div className="border-b rule px-3 py-1.5 font-mono text-[10px] uppercase tracking-widest text-muted">
              {labels[g]}
            </div>
            <table className="w-full border-collapse font-mono text-xs">
              <tbody>
                {board.rows
                  .filter((r) => r.market === g)
                  .map((r, i) => (
                    <tr key={i} className="border-b rule last:border-b-0">
                      <td className="px-3 py-1.5 text-text">{r.selection}</td>
                      <td className="px-3 py-1.5 text-right text-text">
                        {(r.probability * 100).toFixed(1)}%
                      </td>
                      <td className="px-3 py-1.5 text-right text-muted">
                        @{fmtNum(r.fair_odds, 2)}
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        ))}
      </div>
      <p className="mt-2 font-mono text-[10px] text-muted">
        Fair odds = 1 / model probability (no margin). Compare to the Paddy Power
        price; if PP is longer than fair, that&apos;s value.
      </p>
    </div>
  );
}
