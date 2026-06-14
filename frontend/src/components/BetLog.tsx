"use client";

import { useCallback, useEffect, useState } from "react";
import { api, type Bet, type BetSummary } from "@/lib/api";
import { fmtOdds } from "@/lib/format";

/**
 * The bet ledger: every logged bet, its realised result, and aggregate ROI /
 * hit-rate / calibration. Match-market bets auto-settle from full-time scores
 * ("Settle finished"); player props are graded by hand. Opened from the header.
 */
export function BetLog({ onClose }: { onClose: () => void }) {
  const [bets, setBets] = useState<Bet[]>([]);
  const [summary, setSummary] = useState<BetSummary | null>(null);
  const [state, setState] = useState<"loading" | "done" | "error">("loading");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    setState("loading");
    api
      .listBets()
      .then((d) => {
        setBets(d.bets);
        setSummary(d.summary);
        setState("done");
      })
      .catch(() => setState("error"));
  }, []);

  useEffect(() => {
    load();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [load, onClose]);

  async function settleAuto() {
    setBusy(true);
    try {
      await api.settleAuto();
      load();
    } finally {
      setBusy(false);
    }
  }

  async function captureClosing() {
    setBusy(true);
    try {
      await api.captureClosing();
      load();
    } finally {
      setBusy(false);
    }
  }

  async function settle(id: number, result: "won" | "lost" | "void" | "open") {
    await api.settleBet(id, result);
    load();
  }

  async function remove(id: number) {
    await api.deleteBet(id);
    load();
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/70 p-4 md:p-8"
      onClick={onClose}
    >
      <div
        className="w-full max-w-4xl border rule bg-base shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sticky top-0 flex items-baseline justify-between border-b rule bg-base px-4 py-3">
          <h2 className="font-display text-lg font-bold text-text">
            Bet log
            <span className="ml-2 font-mono text-[11px] uppercase tracking-widest text-muted">
              ledger · ROI · calibration
            </span>
          </h2>
          <div className="flex items-center gap-2">
            <button
              onClick={captureClosing}
              disabled={busy}
              className="border rule px-2 py-1 font-mono text-[11px] uppercase tracking-wide text-muted row-hover disabled:opacity-50"
              title="Snapshot current de-vigged prices as the closing line and compute CLV"
            >
              Capture closing
            </button>
            <button
              onClick={settleAuto}
              disabled={busy}
              className="border rule px-2 py-1 font-mono text-[11px] uppercase tracking-wide text-signal row-hover disabled:opacity-50"
            >
              {busy ? "Working…" : "Settle finished"}
            </button>
            <button
              onClick={onClose}
              className="border rule px-2 py-1 font-mono text-[11px] uppercase tracking-wide text-muted row-hover"
            >
              Close ✕
            </button>
          </div>
        </div>

        <div className="p-4 md:p-6">
          {summary && <SummaryRow s={summary} />}

          {state === "loading" && (
            <p className="mt-4 text-sm text-muted">Loading…</p>
          )}
          {state === "error" && (
            <p className="mt-4 text-sm text-negative">Could not load the ledger.</p>
          )}
          {state === "done" && bets.length === 0 && (
            <p className="mt-4 text-sm text-muted">
              No bets logged yet. Hit <span className="text-signal">Log bet</span> on
              any value edge or player prop to start tracking.
            </p>
          )}

          {bets.length > 0 && (
            <div className="mt-4 overflow-x-auto border rule">
              <table className="w-full border-collapse font-mono text-xs">
                <thead>
                  <tr className="border-b rule text-left text-muted">
                    <th className="px-2 py-2 font-medium">Selection</th>
                    <th className="px-2 py-2 font-medium">Market</th>
                    <th className="px-2 py-2 font-medium text-right">Odds</th>
                    <th className="px-2 py-2 font-medium text-right">Stake</th>
                    <th className="px-2 py-2 font-medium">Status</th>
                    <th className="px-2 py-2 font-medium text-right">P/L</th>
                    <th className="px-2 py-2 font-medium text-right">CLV</th>
                    <th className="px-2 py-2 font-medium" />
                  </tr>
                </thead>
                <tbody>
                  {bets.map((b) => (
                    <BetRow
                      key={b.id}
                      b={b}
                      onSettle={settle}
                      onRemove={remove}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <p className="mt-4 font-mono text-[11px] leading-relaxed text-muted">
            Match markets (1X2 / BTTS / totals) grade automatically from full-time
            scores via “Settle finished”. Player props are graded by hand — no
            per-player match events are ingested, so they’re never auto-guessed.
          </p>
        </div>
      </div>
    </div>
  );
}

function SummaryRow({ s }: { s: BetSummary }) {
  const pl = s.profit;
  const plClass =
    pl > 0 ? "text-signal" : pl < 0 ? "text-negative" : "text-text";
  return (
    <div className="grid grid-cols-2 gap-x-6 gap-y-2 border rule p-3 font-mono text-xs md:grid-cols-6">
      <Metric label="Profit (u)" value={`${pl >= 0 ? "+" : ""}${pl.toFixed(2)}`} cls={plClass} />
      <Metric
        label="ROI"
        value={s.roi !== null ? `${(s.roi * 100).toFixed(1)}%` : "—"}
        cls={s.roi !== null && s.roi > 0 ? "text-signal" : s.roi !== null && s.roi < 0 ? "text-negative" : "text-text"}
      />
      <Metric
        label="Hit rate"
        value={s.hit_rate !== null ? `${(s.hit_rate * 100).toFixed(0)}%` : "—"}
      />
      <Metric label="Record" value={`${s.won}-${s.lost}${s.void ? `-${s.void}` : ""}`} />
      <Metric label="Staked (u)" value={s.staked.toFixed(2)} />
      <Metric label="Open" value={String(s.open)} />
      <Metric
        label={`Avg CLV (${s.clv_n})`}
        value={s.avg_clv !== null ? `${s.avg_clv >= 0 ? "+" : ""}${(s.avg_clv * 100).toFixed(1)}%` : "—"}
        cls={s.avg_clv !== null && s.avg_clv > 0 ? "text-signal" : s.avg_clv !== null && s.avg_clv < 0 ? "text-negative" : "text-text"}
      />
      {s.avg_model_prob !== null && s.hit_rate !== null && (
        <div className="col-span-2 md:col-span-6">
          <span className="text-[10px] uppercase tracking-wide text-muted">
            Calibration:
          </span>{" "}
          <span className="text-text">
            model said {(s.avg_model_prob * 100).toFixed(0)}% on average; settled bets
            won {(s.hit_rate * 100).toFixed(0)}%
          </span>
        </div>
      )}
    </div>
  );
}

function Metric({ label, value, cls = "text-text" }: { label: string; value: string; cls?: string }) {
  return (
    <div>
      <div className="text-[10px] uppercase tracking-wide text-muted">{label}</div>
      <div className={cls}>{value}</div>
    </div>
  );
}

function statusClass(status: string): string {
  if (status === "won") return "text-signal";
  if (status === "lost") return "text-negative";
  if (status === "void") return "text-muted";
  return "text-text";
}

function BetRow({
  b,
  onSettle,
  onRemove,
}: {
  b: Bet;
  onSettle: (id: number, r: "won" | "lost" | "void" | "open") => void;
  onRemove: (id: number) => void;
}) {
  const lineStr = b.line !== null ? ` ${b.line}` : "";
  return (
    <tr className="border-b rule last:border-b-0">
      <td className="px-2 py-1.5 text-text">
        {b.player ?? b.selection}
        {b.player && b.selection !== b.player ? "" : ""}
      </td>
      <td className="px-2 py-1.5 text-muted">
        {b.market}
        {lineStr}
        {b.scope === "player" && b.selection && b.player !== b.selection
          ? ` · ${b.selection}`
          : ""}
      </td>
      <td className="px-2 py-1.5 text-right text-muted">{fmtOdds(b.decimal_odds)}</td>
      <td className="px-2 py-1.5 text-right text-muted">{b.stake.toFixed(2)}</td>
      <td className={`px-2 py-1.5 ${statusClass(b.status)}`}>{b.status}</td>
      <td className={`px-2 py-1.5 text-right ${statusClass(b.status)}`}>
        {b.profit !== null ? `${b.profit >= 0 ? "+" : ""}${b.profit.toFixed(2)}` : "—"}
      </td>
      <td
        className={`px-2 py-1.5 text-right ${
          b.clv === null ? "text-muted" : b.clv > 0 ? "text-signal" : b.clv < 0 ? "text-negative" : "text-text"
        }`}
        title={b.closing_odds !== null ? `closing ${b.closing_odds}` : "no closing line captured"}
      >
        {b.clv !== null ? `${b.clv >= 0 ? "+" : ""}${(b.clv * 100).toFixed(1)}%` : "—"}
      </td>
      <td className="px-2 py-1.5 text-right">
        <div className="flex justify-end gap-1">
          {b.status === "open" ? (
            <>
              <Act label="W" title="Won" onClick={() => onSettle(b.id, "won")} />
              <Act label="L" title="Lost" onClick={() => onSettle(b.id, "lost")} />
              <Act label="V" title="Void" onClick={() => onSettle(b.id, "void")} />
            </>
          ) : (
            <Act label="↺" title="Re-open" onClick={() => onSettle(b.id, "open")} />
          )}
          <Act label="✕" title="Delete" onClick={() => onRemove(b.id)} />
        </div>
      </td>
    </tr>
  );
}

function Act({ label, title, onClick }: { label: string; title: string; onClick: () => void }) {
  return (
    <button
      title={title}
      onClick={onClick}
      className="border rule px-1.5 py-0.5 font-mono text-[10px] text-muted row-hover"
    >
      {label}
    </button>
  );
}
