"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  api,
  type Bracket,
  type BracketGroup,
  type BracketMatch,
  type BracketStanding,
} from "@/lib/api";

/**
 * Predicted World Cup wallchart — a for-fun feature, NOT a bet input.
 *
 * Real played group results are blended with model-simulated remaining matches into
 * each group's predicted final table, then the official WC2026 knockout bracket is
 * simulated through to a champion. Any group's remaining matches, or any knockout
 * match, can be re-rolled (real results stay locked); a re-roll cascades downstream.
 */

// Knockout tree (mirror of the backend KNOCKOUT_PAIRS) — used only to lay the
// bracket out as a tree so feeders sit next to the match they flow into.
const PAIRS: Record<number, [number, number]> = {
  89: [74, 77], 90: [73, 75], 91: [76, 78], 92: [79, 80],
  93: [83, 84], 94: [81, 82], 95: [86, 88], 96: [85, 87],
  97: [89, 90], 98: [93, 94], 99: [91, 92], 100: [95, 96],
  101: [97, 98], 102: [99, 100], 104: [101, 102],
};
const FINAL = 104;
const ROUNDS: { key: BracketMatch["round"]; label: string }[] = [
  { key: "R32", label: "Round of 32" },
  { key: "R16", label: "Round of 16" },
  { key: "QF", label: "Quarter-finals" },
  { key: "SF", label: "Semi-finals" },
  { key: "F", label: "Final" },
];

// Tree-order row for every match so each round can be sorted into bracket order.
function treeRows(): Record<number, number> {
  const order: number[] = [];
  const walk = (m: number) => {
    const p = PAIRS[m];
    if (!p) { order.push(m); return; }
    walk(p[0]); walk(p[1]);
  };
  walk(FINAL);
  const row: Record<number, number> = {};
  order.forEach((m, i) => (row[m] = i));
  const rowOf = (m: number): number => {
    if (row[m] != null) return row[m];
    const [a, b] = PAIRS[m];
    return (row[m] = (rowOf(a) + rowOf(b)) / 2);
  };
  Object.keys(PAIRS).forEach((m) => rowOf(Number(m)));
  return row;
}

export function BracketView({ onClose }: { onClose: () => void }) {
  const [bracket, setBracket] = useState<Bracket | null>(null);
  const [state, setState] = useState<"loading" | "done" | "error">("loading");
  const [busy, setBusy] = useState<string | null>(null); // "all" | "grp:A" | "m:104"

  useEffect(() => {
    api.bracket().then((b) => { setBracket(b); setState("done"); }).catch(() => setState("error"));
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const run = useCallback(
    async (tag: string, fn: () => Promise<Bracket>) => {
      setBusy(tag);
      try { setBracket(await fn()); } catch { /* keep prior view */ } finally { setBusy(null); }
    },
    [],
  );

  const rows = useMemo(treeRows, []);
  const knockoutByRound = useMemo(() => {
    const map: Record<string, BracketMatch[]> = {};
    for (const r of ROUNDS) map[r.key] = [];
    bracket?.knockout.forEach((m) => map[m.round]?.push(m));
    for (const k of Object.keys(map)) map[k].sort((a, b) => rows[a.match_no] - rows[b.match_no]);
    return map;
  }, [bracket, rows]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/70 p-2 md:p-6"
      onClick={onClose}
    >
      <div
        className="w-full max-w-[1400px] border rule bg-base shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sticky top-0 z-10 flex items-baseline justify-between border-b rule bg-base px-4 py-3">
          <h2 className="font-display text-lg font-bold text-text">
            Predicted bracket
            <span className="ml-2 font-mono text-[11px] uppercase tracking-widest text-muted">
              real results + simulated rest · for fun
            </span>
          </h2>
          <div className="flex items-center gap-2">
            <button
              onClick={() => run("all", api.resimulateBracket)}
              disabled={busy !== null}
              className="border border-advance px-2 py-1 font-mono text-[11px] uppercase tracking-wide text-advance row-hover disabled:opacity-40"
            >
              {busy === "all" ? "Rolling…" : "↻ Resimulate all"}
            </button>
            <button
              onClick={onClose}
              className="border rule px-2 py-1 font-mono text-[11px] uppercase tracking-wide text-muted row-hover"
            >
              Close ✕
            </button>
          </div>
        </div>

        <div className="space-y-8 p-3 md:p-5">
          {state === "loading" && <p className="text-sm text-muted">Simulating…</p>}
          {state === "error" && (
            <p className="text-sm text-negative">Could not load the bracket. Is the backend running?</p>
          )}

          {bracket && !bracket.available && (
            <p className="text-sm text-muted">
              {bracket.message ?? "No group draw ingested yet."} Run{" "}
              <code className="font-mono text-signal">cli.py groups</code> first.
            </p>
          )}

          {bracket?.available && (
            <>
              <Legend seed={bracket.global_seed} />

              {/* Groups */}
              <section>
                <SectionLabel>Groups — predicted final tables</SectionLabel>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
                  {bracket.groups.map((g) => (
                    <GroupCard
                      key={g.label}
                      group={g}
                      busy={busy === `grp:${g.label}`}
                      disabled={busy !== null}
                      onReroll={() => run(`grp:${g.label}`, () => api.resimulateGroup(g.label))}
                    />
                  ))}
                </div>
              </section>

              {/* Knockout bracket */}
              <section>
                <SectionLabel>Knockout bracket — simulated to a champion</SectionLabel>
                <div className="overflow-x-auto pb-2">
                  <div className="flex min-w-max gap-4">
                    {ROUNDS.map((r) => (
                      <div key={r.key} className="flex w-56 shrink-0 flex-col">
                        <div className="mb-2 font-mono text-[10px] uppercase tracking-widest text-muted">
                          {r.label}
                        </div>
                        <div className="flex flex-1 flex-col justify-around gap-2">
                          {knockoutByRound[r.key].map((m) => (
                            <MatchCard
                              key={m.match_no}
                              match={m}
                              busy={busy === `m:${m.match_no}`}
                              disabled={busy !== null}
                              onReroll={() => run(`m:${m.match_no}`, () => api.resimulateMatch(m.match_no))}
                            />
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
                {bracket.champion && (
                  <div className="mt-4 inline-flex items-center gap-2 border border-advance px-4 py-2">
                    <span className="font-mono text-[11px] uppercase tracking-widest text-muted">
                      Predicted champion
                    </span>
                    <span className="font-display text-xl font-bold text-advance">
                      🏆 {bracket.champion.team}
                    </span>
                  </div>
                )}
              </section>

              {/* Third-place race */}
              <section>
                <SectionLabel>Best thirds — top 8 advance</SectionLabel>
                <ThirdsTable thirds={bracket.thirds} />
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function GroupCard({
  group, busy, disabled, onReroll,
}: { group: BracketGroup; busy: boolean; disabled: boolean; onReroll: () => void }) {
  return (
    <div className="border rule bg-surface/40">
      <div className="flex items-center justify-between border-b rule px-2 py-1.5">
        <div className="flex items-baseline gap-2">
          <span className="font-display text-sm font-bold text-text">Group {group.label}</span>
          <span className="font-mono text-[10px] text-muted">
            {group.complete ? "final" : `${group.played_real}/${group.total_matches} played`}
          </span>
        </div>
        {!group.complete && (
          <button
            onClick={onReroll}
            disabled={disabled}
            title="Re-roll this group's remaining matches"
            className="font-mono text-[11px] text-advance row-hover disabled:opacity-40"
          >
            {busy ? "…" : "↻"}
          </button>
        )}
      </div>
      <table className="w-full font-mono text-[11px]">
        <thead>
          <tr className="text-muted">
            <th className="px-2 py-1 text-left font-normal">#</th>
            <th className="px-1 py-1 text-left font-normal">Team</th>
            <th className="px-1 py-1 text-right font-normal">P</th>
            <th className="px-1 py-1 text-right font-normal">GD</th>
            <th className="px-2 py-1 text-right font-normal">Pts</th>
          </tr>
        </thead>
        <tbody>
          {group.standings.map((r) => (
            <StandingRow key={r.team_id} row={r} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function StandingRow({ row }: { row: BracketStanding }) {
  const qualifies = row.qualified === "W" || row.qualified === "R";
  return (
    <tr className={qualifies ? "text-text" : "text-muted"}>
      <td className="px-2 py-0.5">
        <span className={qualifies ? "text-advance" : ""}>{row.rank}</span>
      </td>
      <td className="px-1 py-0.5 font-body text-[12px]">
        {row.team}
        {row.qualified && (
          <span className="ml-1 font-mono text-[9px] text-advance">{row.qualified}</span>
        )}
      </td>
      <td className="px-1 py-0.5 text-right">{row.played}</td>
      <td className="px-1 py-0.5 text-right">{row.gd > 0 ? `+${row.gd}` : row.gd}</td>
      <td className="px-2 py-0.5 text-right font-semibold text-text">{row.pts}</td>
    </tr>
  );
}

function MatchCard({
  match, busy, disabled, onReroll,
}: { match: BracketMatch; busy: boolean; disabled: boolean; onReroll: () => void }) {
  const homeWon = match.winner === match.home;
  return (
    <div className="group relative border rule bg-surface/40 px-2 py-1.5">
      <Side seed={match.home_seed} name={match.home} goals={match.home_goals} won={homeWon} />
      <Side seed={match.away_seed} name={match.away} goals={match.away_goals} won={!homeWon} />
      {match.pens && (
        <div className="mt-0.5 text-right font-mono text-[9px] text-muted">decided on pens</div>
      )}
      <button
        onClick={onReroll}
        disabled={disabled}
        title="Re-roll this match (cascades downstream)"
        className="absolute right-1 top-1 font-mono text-[11px] text-advance opacity-0 transition-opacity group-hover:opacity-100 disabled:opacity-40"
      >
        {busy ? "…" : "↻"}
      </button>
    </div>
  );
}

function Side({
  seed, name, goals, won,
}: { seed: string | null; name: string; goals: number; won: boolean }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <div className="flex min-w-0 items-baseline gap-1.5">
        {seed && <span className="font-mono text-[9px] text-muted">{seed}</span>}
        <span
          className={`truncate font-body text-[12px] ${won ? "font-semibold text-advance" : "text-muted"}`}
        >
          {name}
        </span>
      </div>
      <span className={`font-mono text-[12px] ${won ? "text-advance" : "text-muted"}`}>{goals}</span>
    </div>
  );
}

function ThirdsTable({ thirds }: { thirds: Bracket["thirds"] }) {
  return (
    <div className="max-w-xl border rule">
      <table className="w-full font-mono text-[11px]">
        <thead>
          <tr className="border-b rule text-muted">
            <th className="px-2 py-1 text-left font-normal">#</th>
            <th className="px-2 py-1 text-left font-normal">Grp</th>
            <th className="px-2 py-1 text-left font-normal">Team</th>
            <th className="px-2 py-1 text-right font-normal">Pts</th>
            <th className="px-2 py-1 text-right font-normal">GD</th>
            <th className="px-2 py-1 text-right font-normal">GF</th>
            <th className="px-2 py-1 text-center font-normal">In</th>
          </tr>
        </thead>
        <tbody>
          {thirds.map((t) => (
            <tr key={t.group} className={t.qualified ? "text-text" : "text-muted opacity-60"}>
              <td className="px-2 py-0.5">{t.rank}</td>
              <td className="px-2 py-0.5">{t.group}</td>
              <td className="px-2 py-0.5 font-body text-[12px]">{t.team}</td>
              <td className="px-2 py-0.5 text-right">{t.pts}</td>
              <td className="px-2 py-0.5 text-right">{t.gd > 0 ? `+${t.gd}` : t.gd}</td>
              <td className="px-2 py-0.5 text-right">{t.gf}</td>
              <td className="px-2 py-0.5 text-center">
                {t.qualified ? <span className="text-advance">✓</span> : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Legend({ seed }: { seed?: number }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-[10px] text-muted">
      <span><span className="text-advance">green</span> = advances / wins</span>
      <span>W/R = group winner / runner-up · 3X = third from group X</span>
      <span>played matches are real; the rest is simulated</span>
      <span>hover a match to re-roll it</span>
      {seed != null && <span className="ml-auto">seed #{seed}</span>}
    </div>
  );
}

function SectionLabel({ children }: { children: React.ReactNode }) {
  return (
    <div className="mb-3 font-mono text-[11px] uppercase tracking-widest text-muted">{children}</div>
  );
}
