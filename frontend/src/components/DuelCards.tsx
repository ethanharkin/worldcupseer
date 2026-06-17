"use client";

import { useEffect, useState } from "react";
import { api, type Duel } from "@/lib/api";
import { fmtNum } from "@/lib/format";

/**
 * Duel Cards — the matchup engine made visible. Each card shows a positional duel
 * as opposing bars (defender fouls-committed vs attacker fouls-drawn) with the
 * elevation the interaction produces over the defender's solo baseline.
 */
export function DuelCards({ matchId }: { matchId: number }) {
  const [duels, setDuels] = useState<Duel[]>([]);
  const [state, setState] = useState<"loading" | "done" | "error">("loading");

  useEffect(() => {
    let stale = false;
    setState("loading");
    api
      .duels(matchId)
      .then((d) => {
        if (stale) return;
        setDuels(d);
        setState("done");
      })
      .catch(() => {
        if (!stale) setState("error");
      });
    return () => {
      stale = true;
    };
  }, [matchId]);

  if (state === "loading")
    return <p className="text-sm text-muted">Building duels…</p>;
  if (state === "error")
    return <p className="text-sm text-negative">Could not load duels.</p>;

  const real = duels.filter((d) => !d.insufficient && d.duel_fouls_expected !== null);
  if (real.length === 0)
    return (
      <p className="text-sm text-muted">
        No duels with sufficient rate data for this match.
      </p>
    );

  // Shared scale so bars are comparable across cards.
  const maxRate = Math.max(
    ...real.flatMap((d) => [
      d.defender_fouls_committed_per90 ?? 0,
      d.attacker_fouls_drawn_per90 ?? 0,
    ]),
    1,
  );

  return (
    <div className="grid gap-3 md:grid-cols-2">
      {real.map((d, i) => (
        <DuelCard key={i} duel={d} maxRate={maxRate} />
      ))}
    </div>
  );
}

function DuelCard({ duel, maxRate }: { duel: Duel; maxRate: number }) {
  const elev = duel.elevation ?? 0;
  const elevPositive = elev > 0.001;
  return (
    <div className="border rule bg-surface p-3">
      <div className="mb-2 flex items-center justify-between">
        <span className="font-mono text-[10px] uppercase tracking-widest text-muted">
          {duel.kind}
        </span>
        <span
          className={`font-mono text-[11px] ${
            elevPositive ? "text-signal" : "text-muted"
          }`}
        >
          {elev >= 0 ? "+" : ""}
          {(elev * 100).toFixed(0)}% vs solo
        </span>
      </div>

      <Bar
        label={`${shortName(duel.defender_name)} · fouls`}
        sub={duel.defender_team}
        value={duel.defender_fouls_committed_per90}
        max={maxRate}
        align="left"
      />
      <div className="my-1 text-center font-mono text-[10px] text-muted">vs</div>
      <Bar
        label={`${shortName(duel.attacker_name)} · drawn`}
        sub={duel.attacker_team}
        value={duel.attacker_fouls_drawn_per90}
        max={maxRate}
        align="left"
        accent
      />

      <div className="mt-3 flex justify-between border-t rule pt-2 font-mono text-[11px]">
        <span className="text-muted">
          exp fouls{" "}
          <span className="text-text">{fmtNum(duel.duel_fouls_expected, 2)}</span>
        </span>
        <span className="text-muted">
          P(&gt;{duel.foul_line}){" "}
          <span className="text-text">{fmtNum(duel.foul_prob, 2)}</span>
        </span>
        <span className="text-muted">
          P(card){" "}
          <span className="text-text">{fmtNum(duel.card_prob, 2)}</span>
        </span>
      </div>
    </div>
  );
}

function Bar({
  label,
  sub,
  value,
  max,
  accent = false,
}: {
  label: string;
  sub: string;
  value: number | null;
  max: number;
  align?: "left";
  accent?: boolean;
}) {
  const pct = value === null ? 0 : Math.min(100, (value / max) * 100);
  return (
    <div>
      <div className="flex items-baseline justify-between font-mono text-[11px]">
        <span className="text-text">{label}</span>
        <span className="text-muted">{fmtNum(value, 2)}/90</span>
      </div>
      <div className="mt-0.5 h-2 w-full bg-base">
        <div
          className={`edge-fill h-2 ${accent ? "bg-signal/40" : "bg-line"}`}
          style={{ width: `${pct}%` }}
        />
      </div>
      <div className="font-mono text-[10px] text-muted">{sub}</div>
    </div>
  );
}

function shortName(name: string): string {
  const parts = name.trim().split(" ");
  return parts.length > 1 ? `${parts[0][0]}. ${parts[parts.length - 1]}` : name;
}
