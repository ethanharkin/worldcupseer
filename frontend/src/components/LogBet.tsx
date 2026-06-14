"use client";

import { useState } from "react";
import { api, type BetCreate } from "@/lib/api";

/**
 * Inline "Log bet" control: a stake field + button that records the current value
 * assessment to the ledger. `build` turns a stake into the full BetCreate body so
 * the caller controls which numbers (odds, model prob, edge) get stamped in.
 */
export function LogBet({
  build,
  suggestedStake,
}: {
  build: (stake: number) => BetCreate;
  suggestedStake?: number | null;
}) {
  const [stake, setStake] = useState(
    suggestedStake ? suggestedStake.toFixed(2) : "",
  );
  const [state, setState] = useState<"idle" | "saving" | "done" | "error">("idle");

  function log() {
    const s = parseFloat(stake);
    if (!s || s <= 0) return;
    setState("saving");
    api
      .createBet(build(s))
      .then(() => setState("done"))
      .catch(() => setState("error"));
  }

  if (state === "done")
    return <span className="font-mono text-[10px] text-signal">logged ✓</span>;

  return (
    <div className="flex items-center gap-1">
      <input
        value={stake}
        onChange={(e) => setStake(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && log()}
        placeholder="stake"
        inputMode="decimal"
        className="w-16 border rule bg-base px-1.5 py-0.5 font-mono text-[11px] text-text placeholder:text-muted"
      />
      <button
        onClick={log}
        disabled={state === "saving"}
        className="border rule px-2 py-0.5 font-mono text-[10px] uppercase tracking-wide text-muted row-hover disabled:opacity-50"
      >
        {state === "saving" ? "…" : "Log bet"}
      </button>
      {state === "error" && (
        <span className="font-mono text-[10px] text-negative">failed</span>
      )}
    </div>
  );
}
