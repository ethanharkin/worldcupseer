"use client";

import { useEffect, useState } from "react";
import {
  api,
  type PlayerBoard as Board,
  type TeamPlayerBoard,
  type PlayerPropEntry,
  type ValueResult,
} from "@/lib/api";
import { confidenceClass, fmtOdds } from "@/lib/format";
import { LogBet } from "@/components/LogBet";

/**
 * Per-team player predictions for a fixture: who's most likely to score and to
 * commit fouls (opponent-adjusted), ranked. Click a row to enter the Paddy Power
 * price inline and see edge / EV / a conservative Kelly stake — the same model
 * probability shown on the row, never a second figure. The amber signal appears
 * only on real +EV.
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
      <p className="mb-2 font-mono text-[11px] text-muted">
        Click a player to enter the Paddy Power price and flag value.
      </p>
      <div className="grid gap-4 md:grid-cols-2">
        <TeamColumn board={board.home} side="home" fixtureId={fixtureId} />
        <TeamColumn board={board.away} side="away" fixtureId={fixtureId} />
      </div>
    </div>
  );
}

function TeamColumn({
  board,
  side,
  fixtureId,
}: {
  board: TeamPlayerBoard;
  side: "home" | "away";
  fixtureId: number;
}) {
  return (
    <div className="border rule">
      <div className="border-b rule px-3 py-1.5 font-display text-sm font-semibold text-text">
        {board.team}
      </div>
      <List
        title="Anytime scorer"
        rows={board.scorers}
        market="anytime_goalscorer"
        side={side}
        fixtureId={fixtureId}
      />
      <List
        title="Anytime assist"
        rows={board.assists}
        market="anytime_assist"
        side={side}
        fixtureId={fixtureId}
      />
      <List
        title="Shots Over 1.5"
        rows={board.shots}
        market="shots"
        side={side}
        fixtureId={fixtureId}
      />
      <List
        title="Shots on target Over 0.5"
        rows={board.sot}
        market="shots_on_target"
        side={side}
        fixtureId={fixtureId}
      />
      <List
        title="Fouls Over 1.5"
        rows={board.foulers}
        market="player_fouls"
        side={side}
        fixtureId={fixtureId}
      />
      <List
        title="To be carded"
        rows={board.cards}
        market="player_card"
        side={side}
        fixtureId={fixtureId}
      />
    </div>
  );
}

function List({
  title,
  rows,
  market,
  side,
  fixtureId,
}: {
  title: string;
  rows: PlayerPropEntry[];
  market: string;
  side: "home" | "away";
  fixtureId: number;
}) {
  const [openIdx, setOpenIdx] = useState<number | null>(null);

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
          {rows.slice(0, 6).map((r, i) => {
            const open = openIdx === i;
            return (
              <RowGroup
                key={i}
                row={r}
                open={open}
                onToggle={() => setOpenIdx(open ? null : i)}
                market={market}
                side={side}
                fixtureId={fixtureId}
              />
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function RowGroup({
  row,
  open,
  onToggle,
  market,
  side,
  fixtureId,
}: {
  row: PlayerPropEntry;
  open: boolean;
  onToggle: () => void;
  market: string;
  side: "home" | "away";
  fixtureId: number;
}) {
  return (
    <>
      <tr
        className={`row-hover cursor-pointer ${open ? "bg-surface" : ""}`}
        title={row.minutes_basis ?? ""}
        onClick={onToggle}
      >
        <td className="px-3 py-1 text-text">
          {row.player}
          {row.saved && (
            <span
              className={`ml-2 font-mono text-[10px] ${
                row.saved.is_value ? "text-signal" : "text-muted"
              }`}
              title="saved price edge"
            >
              {row.saved.edge >= 0 ? "+" : ""}
              {(row.saved.edge * 100).toFixed(1)}pt
            </span>
          )}
        </td>
        <td className="px-3 py-1 text-right text-muted">{row.position ?? ""}</td>
        <td className="px-3 py-1 text-right text-muted">
          {row.exp_minutes !== null ? `${Math.round(row.exp_minutes)}'` : ""}
        </td>
        <td className="px-3 py-1 text-right text-text">
          {(row.probability * 100).toFixed(0)}%
        </td>
        <td className={`px-3 py-1 text-right ${confidenceClass(row.confidence)}`}>
          {row.confidence[0]}
        </td>
      </tr>
      {open && (
        <tr className="bg-surface">
          <td colSpan={5} className="px-3 pb-3 pt-1">
            <ValueEditor
              fixtureId={fixtureId}
              side={side}
              market={market}
              row={row}
            />
          </td>
        </tr>
      )}
    </>
  );
}

function ValueEditor({
  fixtureId,
  side,
  market,
  row,
}: {
  fixtureId: number;
  side: "home" | "away";
  market: string;
  row: PlayerPropEntry;
}) {
  const [over, setOver] = useState(row.saved ? String(row.saved.over_odds) : "");
  const [under, setUnder] = useState(
    row.saved?.under_odds ? String(row.saved.under_odds) : "",
  );
  const [result, setResult] = useState<ValueResult | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "error">("idle");
  const [exState, setExState] = useState<"idle" | "loading" | "error">("idle");
  const [cleared, setCleared] = useState(false);

  const callParams = (explain: boolean) => ({
    player: row.player,
    side,
    market,
    over_odds: parseFloat(over),
    under_odds: under ? parseFloat(under) : undefined,
    line: row.line ?? undefined,
    explain,
  });

  function assess() {
    const o = parseFloat(over);
    if (!o || o <= 1) return;
    setState("loading");
    setResult(null);
    setCleared(false);
    api
      .playerValue(fixtureId, callParams(false))
      .then((r) => {
        setResult(r);
        setState("idle");
        // Persist the price so the board shows this edge on reload.
        api
          .savePlayerOdds(fixtureId, {
            player: row.player,
            side,
            market,
            line: row.line,
            over_odds: o,
            under_odds: under ? parseFloat(under) : undefined,
          })
          .catch(() => {});
      })
      .catch(() => setState("error"));
  }

  function explain() {
    if (!parseFloat(over)) return;
    setExState("loading");
    api
      .playerValue(fixtureId, callParams(true))
      .then((r) => {
        setResult(r);
        setExState(r.summary ? "idle" : "error");
      })
      .catch(() => setExState("error"));
  }

  function clear() {
    api
      .clearPlayerOdds(fixtureId, { player: row.player, market, line: row.line })
      .catch(() => {});
    setResult(null);
    setOver("");
    setUnder("");
    setCleared(true);
  }

  // Show the live assessment if there is one, else the saved price's edge.
  const view = result
    ? {
        odds: result.decimal_odds,
        edge: result.edge,
        ev: result.ev_per_unit,
        isValue: result.is_value,
        fair: result.fair_probability,
        devigged: result.devigged,
        stake: result.suggested_stake,
        modelProb: result.model_probability,
        selection: result.selection,
        confidence: result.confidence,
        summary: result.summary,
      }
    : !cleared && row.saved
    ? {
        odds: row.saved.over_odds,
        edge: row.saved.edge,
        ev: row.saved.ev_per_unit,
        isValue: row.saved.is_value,
        fair: row.saved.fair_probability,
        devigged: row.saved.devigged,
        stake: row.saved.suggested_stake,
        modelProb: row.probability,
        selection: row.player,
        confidence: row.confidence,
        summary: null as string | null,
      }
    : null;

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <input
          value={over}
          onChange={(e) => setOver(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && assess()}
          placeholder="PP price (Over/Yes)"
          inputMode="decimal"
          className="w-32 border rule bg-base px-2 py-1 font-mono text-xs text-text placeholder:text-muted"
        />
        <input
          value={under}
          onChange={(e) => setUnder(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && assess()}
          placeholder="complement (de-vig)"
          inputMode="decimal"
          className="w-36 border rule bg-base px-2 py-1 font-mono text-xs text-text placeholder:text-muted"
        />
        <button
          onClick={assess}
          disabled={state === "loading"}
          className="border rule px-3 py-1 font-mono text-xs text-signal row-hover disabled:opacity-50"
        >
          {state === "loading" ? "Assessing…" : "Assess"}
        </button>
        {view && (
          <span
            className={`font-mono text-[10px] uppercase tracking-wide ${
              view.isValue ? "text-signal" : "text-negative"
            }`}
          >
            {view.isValue ? "VALUE" : "no value"}
          </span>
        )}
        {view && (
          <button
            onClick={clear}
            className="border rule px-2 py-1 font-mono text-[10px] uppercase tracking-wide text-muted row-hover"
          >
            Clear
          </button>
        )}
      </div>

      {state === "error" && (
        <p className="mt-2 font-mono text-[11px] text-negative">
          Insufficient data for this player/market.
        </p>
      )}

      {view && (
        <div className="mt-2">
          <div className="flex flex-wrap gap-x-5 gap-y-1 font-mono text-[11px] text-muted">
            <span>
              odds <span className="text-text">{fmtOdds(view.odds)}</span>
            </span>
            <span>
              edge{" "}
              <span className={view.isValue ? "text-signal" : "text-text"}>
                {view.edge >= 0 ? "+" : ""}
                {(view.edge * 100).toFixed(1)}pt
              </span>
            </span>
            <span>
              EV/unit{" "}
              <span className={view.isValue ? "text-signal" : "text-text"}>
                {view.ev >= 0 ? "+" : ""}
                {view.ev.toFixed(3)}
              </span>
            </span>
            <span>
              {view.devigged ? "fair (de-vig)" : "implied (1-sided)"}{" "}
              <span className="text-text">{(view.fair * 100).toFixed(0)}%</span>
            </span>
            <span>
              {view.stake !== null
                ? `¼-Kelly ${view.stake.toFixed(2)}`
                : "set bankroll"}
            </span>
          </div>
          <div className="mt-2 space-y-2">
            {view.summary ? (
              <p className="text-xs leading-relaxed text-text">{view.summary}</p>
            ) : (
              <div className="flex items-center gap-2">
                <button
                  onClick={explain}
                  disabled={exState === "loading"}
                  className="border rule px-2 py-0.5 font-mono text-[10px] uppercase tracking-wide row-hover text-muted disabled:opacity-50"
                >
                  {exState === "loading" ? "Asking Claude…" : "Explain ▸"}
                </button>
                {exState === "error" && (
                  <span className="font-mono text-[10px] text-negative">
                    no write-up (set ANTHROPIC_API_KEY?)
                  </span>
                )}
              </div>
            )}
            <LogBet
              suggestedStake={view.stake}
              build={(stake) => ({
                fixture_id: fixtureId,
                scope: "player",
                market,
                selection: view.selection,
                player: row.player,
                side,
                line: row.line,
                decimal_odds: view.odds,
                stake,
                model_probability: view.modelProb,
                fair_probability: view.fair,
                edge: view.edge,
                ev_per_unit: view.ev,
                confidence: view.confidence,
              })}
            />
          </div>
        </div>
      )}
    </div>
  );
}
