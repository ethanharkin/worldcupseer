"use client";

import { useEffect, useState } from "react";
import { api, type PlayerBoard as Board, type TeamPlayerBoard, type PlayerPropEntry } from "@/lib/api";
import { confidenceClass } from "@/lib/format";

/**
 * Per-team player predictions for a fixture: who's most likely to score and to
 * commit fouls (opponent-adjusted), ranked. The richer player-vs-player duel
 * elevation (Duel Cards) needs published lineups; this works off squads + rates.
 */
export function PlayerBoard({ fixtureId }: { fixtureId: number }) {
  const [board, setBoard] = useState<Board | null>(null);
  const [state, setState] = useState<"loading" | "done" | "error">("loading");

  useEffect(() => {
    let stale = false;
    setState("loading");
    api
      .playerBoard(fixtureId)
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
    return <p className="text-sm text-muted">Modelling players… (a few seconds)</p>;
  if (state === "error")
    return <p className="text-sm text-negative">Could not load the player board.</p>;
  if (!board)
    return (
      <p className="text-sm text-muted">
        No player board — needs squads + player rates. Run{" "}
        <code className="font-mono text-signal">cli.py squads</code>.
      </p>
    );

  return (
    <div>
      <p className="mb-2 font-mono text-[11px] text-muted">{board.source_note}</p>
      <div className="grid gap-4 md:grid-cols-2">
        <TeamColumn board={board.home} />
        <TeamColumn board={board.away} />
      </div>
    </div>
  );
}

function TeamColumn({ board }: { board: TeamPlayerBoard }) {
  return (
    <div className="border rule">
      <div className="border-b rule px-3 py-1.5 font-display text-sm font-semibold text-text">
        {board.team}
      </div>
      <List title="Anytime scorer" rows={board.scorers} />
      <List title="Fouls Over 1.5" rows={board.foulers} />
      <List title="To be carded" rows={board.cards} />
    </div>
  );
}

function List({ title, rows }: { title: string; rows: PlayerPropEntry[] }) {
  if (rows.length === 0)
    return (
      <div className="border-b rule px-3 py-2 last:border-b-0">
        <div className="font-mono text-[10px] uppercase tracking-widest text-muted">
          {title}
        </div>
        <div className="mt-1 text-xs text-muted">no rated players</div>
      </div>
    );
  return (
    <div className="border-b rule last:border-b-0">
      <div className="px-3 pt-2 font-mono text-[10px] uppercase tracking-widest text-muted">
        {title}
      </div>
      <table className="w-full border-collapse font-mono text-xs">
        <tbody>
          {rows.slice(0, 6).map((r, i) => (
            <tr key={i} className="row-hover" title={r.minutes_basis ?? ""}>
              <td className="px-3 py-1 text-text">{r.player}</td>
              <td className="px-3 py-1 text-right text-muted">{r.position ?? ""}</td>
              <td className="px-3 py-1 text-right text-muted">
                {r.exp_minutes !== null ? `${Math.round(r.exp_minutes)}'` : ""}
              </td>
              <td className="px-3 py-1 text-right text-text">
                {(r.probability * 100).toFixed(0)}%
              </td>
              <td className={`px-3 py-1 text-right ${confidenceClass(r.confidence)}`}>
                {r.confidence[0]}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
