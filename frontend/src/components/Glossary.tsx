"use client";

import { useEffect } from "react";

/**
 * Plain-English reference for the betting terms used across the terminal. Opened
 * from the header; closes on backdrop click or Escape. Pure reference content —
 * no data, no numbers from the model.
 */
type Term = { term: string; body: React.ReactNode };

const SECTIONS: { heading: string; terms: Term[] }[] = [
  {
    heading: "The odds",
    terms: [
      {
        term: "Decimal odds (e.g. 2.40)",
        body: "Total return per £1 staked, including your stake. £1 at 2.40 returns £2.40 (£1.40 profit).",
      },
      {
        term: "Fractional odds (e.g. 7/5)",
        body: "The same price as profit-to-stake: stake 5 to win 7. 2/1 = 3.00, evens (1/1) = 2.00, 1/4 = 1.25.",
      },
      {
        term: "Line",
        body: "The threshold for an over/under market — Fouls Over 1.5, Total Goals Over 2.5. 'Over 1.5' means two or more.",
      },
      {
        term: "Complement",
        body: "The opposite side of the same market from the same bookmaker (Under to your Over, No to your Yes). Entering it lets the app remove the vig.",
      },
    ],
  },
  {
    heading: "Price → probability",
    terms: [
      {
        term: "Implied probability",
        body: "What the price says the chance is: 1 ÷ decimal odds. 2.40 → 41.7%. Inflated by the bookmaker's margin.",
      },
      {
        term: "Overround / vig (margin)",
        body: "Bookmakers price both sides to sum to more than 100%; the excess is their built-in profit margin.",
      },
      {
        term: "Fair probability (de-vigged)",
        body: "The implied probability with the margin stripped out — the honest estimate to compare against. Needs both sides; with one price the app shows 'implied (1-sided)' and flags the vig isn't removed.",
      },
    ],
  },
  {
    heading: "Model & comparison",
    terms: [
      {
        term: "Model probability",
        body: "The app's own estimate from ingested rates, opponent strength, the Elo anchor and expected minutes. The only number from data — never from the LLM.",
      },
      {
        term: "Edge (pt)",
        body: "Model probability minus fair probability, in percentage points. Positive = the price looks too long = potential value. Drives the amber VALUE signal.",
      },
      {
        term: "EV/unit",
        body: "Expected value per £1 staked — the long-run average profit if you made this exact bet many times. +0.27 = +27p per £1. Negative EV means the price is too short; skip.",
      },
      {
        term: "VALUE / no value",
        body: "The verdict: VALUE (amber) only when EV is positive at that price; no value otherwise.",
      },
    ],
  },
  {
    heading: "Sizing & trust",
    terms: [
      {
        term: "¼-Kelly stake",
        body: "The Kelly criterion gives the mathematically optimal bankroll fraction for an edge; it's aggressive, so the app stakes a quarter of it. Shows an amount once BANKROLL is set in .env, else 'set bankroll'. Treat as a ceiling.",
      },
      {
        term: "Confidence",
        body: "A sample-size band (high / medium / low / insufficient), not a probability. Reflects how many matches/minutes the rate rests on. 'insufficient' = real number but thin data — lower trust, smaller stake.",
      },
    ],
  },
  {
    heading: "The model",
    terms: [
      {
        term: "Poisson distribution",
        body: "The engine behind every probability. From one input — λ, the expected count (per-90 rate × expected minutes × opponent × venue) — it gives the chance of 0, 1, 2… events. Anytime scorer = 1 − P(0 goals). Match markets use one Poisson per team's goals.",
      },
      {
        term: "Elo anchor",
        body: "Cross-confederation strength rating that corrects how expected goals are split between two teams, so a side that scored freely against weak opponents isn't overrated.",
      },
      {
        term: "Shrinkage",
        body: "Empirical-Bayes adjustment that pulls small-sample rates toward the population average, so a player with very few minutes isn't trusted at face value.",
      },
    ],
  },
];

export function Glossary({ onClose }: { onClose: () => void }) {
  useEffect(() => {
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
            Glossary
            <span className="ml-2 font-mono text-[11px] uppercase tracking-widest text-muted">
              betting terms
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
          {SECTIONS.map((s) => (
            <section key={s.heading}>
              <h3 className="mb-2 font-mono text-[11px] uppercase tracking-widest text-signal">
                {s.heading}
              </h3>
              <dl className="space-y-3">
                {s.terms.map((t) => (
                  <div key={t.term} className="grid gap-1 md:grid-cols-[200px_1fr] md:gap-4">
                    <dt className="font-mono text-xs font-semibold text-text">
                      {t.term}
                    </dt>
                    <dd className="text-sm leading-relaxed text-muted">{t.body}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}

          <p className="border-t rule pt-4 font-mono text-[11px] leading-relaxed text-muted">
            Worth a bet when model probability beats the fair (de-vigged)
            probability — that gap is the edge, which becomes positive EV/unit, and
            the ¼-Kelly stake says how much to risk, scaled by confidence in the
            data. Every figure traces to ingested data; nothing is fabricated.
          </p>
        </div>
      </div>
    </div>
  );
}
