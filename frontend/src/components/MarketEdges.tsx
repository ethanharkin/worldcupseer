"use client";

import { useEffect, useState } from "react";
import { api, type ValueResult } from "@/lib/api";
import { EdgeMeter } from "@/components/EdgeMeter";
import { LogBet } from "@/components/LogBet";
import { fmtOdds } from "@/lib/format";

/**
 * Automatic match-market edges: the model probability (from national-team rates)
 * vs the de-vigged Paddy Power price. The Edge Meter fills amber on real +EV.
 */
export function MarketEdges({ fixtureId }: { fixtureId: number }) {
  const [rows, setRows] = useState<ValueResult[]>([]);
  const [state, setState] = useState<"loading" | "done" | "error">("loading");

  useEffect(() => {
    let stale = false;
    setState("loading");
    api
      .fixtureMarkets(fixtureId)
      .then((r) => {
        if (stale) return;
        setRows(r);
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
    return <p className="text-sm text-muted">Computing edges…</p>;
  if (state === "error")
    return <p className="text-sm text-negative">Could not compute edges.</p>;
  if (rows.length === 0)
    return (
      <p className="text-sm text-muted">
        No automatic edges yet — needs both de-vigged odds and national-team rates
        for these teams. (Run <code className="font-mono text-signal">cli.py odds</code>{" "}
        and <code className="font-mono text-signal">cli.py team-stats</code>.)
      </p>
    );

  const note = rows[0].notes.find((n) => n.startsWith("team goal rates"));

  return (
    <div>
      {note && (
        <p className="mb-3 font-mono text-[11px] text-muted">{note}</p>
      )}
      <div className="space-y-3">
        {rows.map((r, i) => (
          <EdgeRow key={i} fixtureId={fixtureId} r={r} />
        ))}
      </div>
    </div>
  );
}

function EdgeRow({ fixtureId, r }: { fixtureId: number; r: ValueResult }) {
  const [summary, setSummary] = useState<string | null>(r.summary);
  const [exState, setExState] = useState<"idle" | "loading" | "error">("idle");

  function explain() {
    setExState("loading");
    api
      .explainMarket(fixtureId, r.market, r.selection, r.line)
      .then((res) => {
        setSummary(res.summary);
        setExState(res.summary ? "idle" : "error");
      })
      .catch(() => setExState("error"));
  }

  return (
    <div className="border rule p-3">
      <div className="mb-2 flex items-baseline justify-between font-mono text-xs">
        <span className="text-text">{r.selection}</span>
        <span className="text-muted">
          PP {fmtOdds(r.decimal_odds)} ·{" "}
          <span className={r.is_value ? "text-signal" : "text-negative"}>
            {r.is_value ? "VALUE" : "no value"}
          </span>
        </span>
      </div>
      <EdgeMeter modelProb={r.model_probability} bookProb={r.fair_probability} />
      <div className="mt-2 flex justify-between font-mono text-[11px] text-muted">
        <span>
          edge{" "}
          <span className={r.is_value ? "text-signal" : "text-text"}>
            {r.edge >= 0 ? "+" : ""}
            {(r.edge * 100).toFixed(1)}pt
          </span>
        </span>
        <span>
          EV/unit{" "}
          <span className={r.is_value ? "text-signal" : "text-text"}>
            {r.ev_per_unit >= 0 ? "+" : ""}
            {r.ev_per_unit.toFixed(3)}
          </span>
        </span>
        <span>
          {r.suggested_stake !== null
            ? `¼-Kelly ${r.suggested_stake.toFixed(2)}`
            : "set bankroll"}
        </span>
        <span>conf {r.confidence}</span>
      </div>
      <div className="mt-2 space-y-2 border-t rule pt-2">
        {summary ? (
          <p className="text-xs leading-relaxed text-text">{summary}</p>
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
          suggestedStake={r.suggested_stake}
          build={(stake) => ({
            fixture_id: fixtureId,
            scope: "match",
            market: r.market,
            selection: r.selection,
            line: r.line,
            decimal_odds: r.decimal_odds,
            stake,
            model_probability: r.model_probability,
            fair_probability: r.fair_probability,
            edge: r.edge,
            ev_per_unit: r.ev_per_unit,
            confidence: r.confidence,
          })}
        />
      </div>
    </div>
  );
}
