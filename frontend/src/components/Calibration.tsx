"use client";

import { useEffect, useState } from "react";
import {
  api,
  type Calibration as Cal,
  type CalibrationBucket,
  type PropCalibration,
} from "@/lib/api";

/**
 * Is the model trustworthy? Two honest reliability checks: the cached leave-one-out
 * backtest (the model's spine vs real StatsBomb outcomes — beats the naive 0.25
 * Brier baseline) and the live ledger (what the model said vs what your settled
 * bets actually did). Opened from the header. Nothing here is fabricated.
 */
export function Calibration({ onClose }: { onClose: () => void }) {
  const [cal, setCal] = useState<Cal | null>(null);
  const [state, setState] = useState<"loading" | "done" | "error">("loading");

  useEffect(() => {
    api
      .calibration()
      .then((c) => {
        setCal(c);
        setState("done");
      })
      .catch(() => setState("error"));
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/70 p-4 md:p-8"
      onClick={onClose}
    >
      <div
        className="w-full max-w-3xl border rule bg-base shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sticky top-0 flex items-baseline justify-between border-b rule bg-base px-4 py-3">
          <h2 className="font-display text-lg font-bold text-text">
            Calibration
            <span className="ml-2 font-mono text-[11px] uppercase tracking-widest text-muted">
              is the model trustworthy?
            </span>
          </h2>
          <button
            onClick={onClose}
            className="border rule px-2 py-1 font-mono text-[11px] uppercase tracking-wide text-muted row-hover"
          >
            Close ✕
          </button>
        </div>

        <div className="space-y-6 p-4 md:p-6">
          {state === "loading" && <p className="text-sm text-muted">Loading…</p>}
          {state === "error" && (
            <p className="text-sm text-negative">Could not load calibration.</p>
          )}

          {cal && (
            <>
              <LedgerSection cal={cal} />
              <BacktestSection cal={cal} />
              <p className="border-t rule pt-4 font-mono text-[11px] leading-relaxed text-muted">
                Brier score: mean squared error of probabilities (lower is better;
                0.25 = always guessing 50/50). “Observed” in each bucket is how often
                things actually happened at that predicted probability — close to
                “predicted” means well-calibrated.
              </p>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function LedgerSection({ cal }: { cal: Cal }) {
  const l = cal.ledger;
  return (
    <section>
      <h3 className="mb-2 font-mono text-[11px] uppercase tracking-widest text-signal">
        Live ledger — model vs your settled bets
      </h3>
      {l.n === 0 ? (
        <p className="text-sm text-muted">
          No settled bets yet. As you log and settle bets, this shows whether flagged
          bets win as often as the model predicted.
        </p>
      ) : (
        <div>
          <div className="mb-2 flex flex-wrap gap-x-6 gap-y-1 font-mono text-xs text-muted">
            <span>
              n <span className="text-text">{l.n}</span>
            </span>
            <span>
              Brier <span className="text-text">{l.brier?.toFixed(3)}</span>
            </span>
            <span>
              model said{" "}
              <span className="text-text">
                {l.mean_pred !== null ? `${(l.mean_pred * 100).toFixed(0)}%` : "—"}
              </span>
            </span>
            <span>
              actually won{" "}
              <span className="text-text">
                {l.observed !== null ? `${(l.observed * 100).toFixed(0)}%` : "—"}
              </span>
            </span>
          </div>
          <BucketTable buckets={l.buckets} />
        </div>
      )}
    </section>
  );
}

function BacktestSection({ cal }: { cal: Cal }) {
  const bt = cal.backtest;
  return (
    <section>
      <h3 className="mb-2 font-mono text-[11px] uppercase tracking-widest text-signal">
        Model backtest — leave-one-out vs real outcomes
      </h3>
      {!bt ? (
        <p className="text-sm text-muted">
          No backtest cached yet. Run{" "}
          <code className="font-mono text-signal">cli.py calibrate</code> (slow —
          re-reads StatsBomb event data) to populate this.
        </p>
      ) : (
        <div className="space-y-4">
          <p className="font-mono text-[11px] text-muted">
            cached {new Date(bt.created_at).toLocaleString()} · {bt.competition}/
            {bt.season} · naive baseline Brier = 0.250
          </p>
          {Object.entries(bt.props).map(([key, c]) => (
            <PropBlock key={key} label={key} c={c} />
          ))}
        </div>
      )}
    </section>
  );
}

function PropBlock({ label, c }: { label: string; c: PropCalibration }) {
  if (c.n === 0)
    return (
      <div className="border rule p-2 font-mono text-xs text-muted">
        {label}: {c.note}
      </div>
    );
  const beatsNaive = c.brier !== null && c.brier < 0.25;
  return (
    <div className="border rule p-2">
      <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2">
        <span className="font-mono text-xs text-text">{label}</span>
        <span className="font-mono text-[11px] text-muted">
          n={c.n} · base {c.base_rate} · pred {c.mean_pred} · Brier{" "}
          <span className={beatsNaive ? "text-signal" : "text-negative"}>
            {c.brier}
          </span>{" "}
          · LogLoss {c.log_loss}
        </span>
      </div>
      <BucketTable buckets={c.buckets} />
    </div>
  );
}

function BucketTable({ buckets }: { buckets: CalibrationBucket[] }) {
  if (buckets.length === 0)
    return <p className="font-mono text-[11px] text-muted">no buckets</p>;
  return (
    <table className="w-full border-collapse font-mono text-[11px]">
      <thead>
        <tr className="text-left text-muted">
          <th className="py-0.5 pr-3 font-medium">pred range</th>
          <th className="py-0.5 pr-3 font-medium text-right">n</th>
          <th className="py-0.5 pr-3 font-medium text-right">predicted</th>
          <th className="py-0.5 font-medium text-right">observed</th>
        </tr>
      </thead>
      <tbody>
        {buckets.map((b) => (
          <tr key={b.range} className="text-muted">
            <td className="py-0.5 pr-3">{b.range}</td>
            <td className="py-0.5 pr-3 text-right">{b.n}</td>
            <td className="py-0.5 pr-3 text-right text-text">
              {(b.mean_pred * 100).toFixed(0)}%
            </td>
            <td className="py-0.5 text-right text-text">
              {(b.observed * 100).toFixed(0)}%
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
