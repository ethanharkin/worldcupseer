"use client";

import { useEffect, useState } from "react";
import { api, type DeviggedMarket } from "@/lib/api";
import { fmtNum, fmtOdds } from "@/lib/format";

/**
 * Ingested bookmaker odds for a fixture, de-vigged into fair probabilities.
 * Single-sided prices (manual player props) are shown with the vig-not-removed
 * caveat. The market's overround is shown so the bookmaker's margin is visible.
 */
export function OddsPanel({ fixtureId }: { fixtureId: number }) {
  const [markets, setMarkets] = useState<DeviggedMarket[]>([]);
  const [state, setState] = useState<"loading" | "done" | "error">("loading");

  useEffect(() => {
    let stale = false;
    setState("loading");
    api
      .deviggedOdds(fixtureId)
      .then((m) => {
        if (stale) return;
        setMarkets(m);
        setState("done");
      })
      .catch(() => {
        if (!stale) setState("error");
      });
    return () => {
      stale = true;
    };
  }, [fixtureId]);

  if (state === "loading") return <p className="text-sm text-muted">Loading odds…</p>;
  if (state === "error")
    return <p className="text-sm text-negative">Could not load odds.</p>;
  if (markets.length === 0)
    return (
      <p className="text-sm text-muted">
        No ingested odds for this fixture. Run{" "}
        <code className="font-mono text-signal">python cli.py odds</code> (needs
        ODDS_API_KEY), or add a manual price.
      </p>
    );

  return (
    <div className="space-y-3">
      {markets.map((m, i) => (
        <div key={i} className="border rule">
          <div className="flex items-center justify-between border-b rule px-3 py-1.5 font-mono text-[11px]">
            <span className="text-text">
              {m.bookmaker} · {m.market}
              {m.line !== null ? ` @ ${m.line}` : ""}
            </span>
            <span className="text-muted">
              {m.devigged
                ? `de-vigged · overround ${m.overround !== null ? (m.overround * 100).toFixed(1) + "%" : "—"}`
                : "single-sided · vig NOT removed"}
            </span>
          </div>
          <table className="w-full border-collapse font-mono text-xs">
            <tbody>
              {m.outcomes.map((o, j) => (
                <tr key={j} className="border-b rule last:border-b-0">
                  <td className="px-3 py-1.5 text-text">{o.selection}</td>
                  <td className="px-3 py-1.5 text-right text-muted">{fmtOdds(o.price_decimal)}</td>
                  <td className="px-3 py-1.5 text-right text-muted">
                    impl {fmtNum(o.implied, 3)}
                  </td>
                  <td className="px-3 py-1.5 text-right text-text">
                    fair {fmtNum(o.fair, 3)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}
