"use client";

import { useState } from "react";
import { api, type Prop, type ValueResult } from "@/lib/api";
import { EdgeMeter } from "@/components/EdgeMeter";
import { confidenceClass, fmtNum, fmtOdds } from "@/lib/format";

/**
 * Prop board + value workbench. Search a player, see model probabilities for
 * every prop, then select one to enter the Paddy Power price and see the Edge
 * Meter, edge/EV and a conservative Kelly stake. The amber signal appears only
 * on real +EV.
 */
export function PropBoard({ defaultOpponent }: { defaultOpponent?: string }) {
  const [player, setPlayer] = useState("");
  const [opponent, setOpponent] = useState(defaultOpponent ?? "");
  const [props, setProps] = useState<Prop[]>([]);
  const [selected, setSelected] = useState<Prop | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "done" | "error">("idle");

  async function search(e: React.FormEvent) {
    e.preventDefault();
    if (player.trim().length < 2) return;
    setState("loading");
    setSelected(null);
    try {
      setProps(await api.playerProps(player.trim(), opponent.trim() || undefined));
      setState("done");
    } catch {
      setState("error");
    }
  }

  return (
    <div>
      <form onSubmit={search} className="mb-3 flex flex-wrap gap-2">
        <input
          value={player}
          onChange={(e) => setPlayer(e.target.value)}
          placeholder="Player (e.g. Messi)"
          className="flex-1 border rule bg-base px-3 py-2 font-mono text-sm text-text placeholder:text-muted"
        />
        <input
          value={opponent}
          onChange={(e) => setOpponent(e.target.value)}
          placeholder="Opponent team (optional)"
          className="flex-1 border rule bg-base px-3 py-2 font-mono text-sm text-text placeholder:text-muted"
        />
        <button
          type="submit"
          className="border rule px-4 py-2 font-mono text-sm text-signal row-hover"
        >
          Model props
        </button>
      </form>

      {state === "loading" && <p className="text-sm text-muted">Modelling…</p>}
      {state === "error" && (
        <p className="text-sm text-negative">Backend unreachable on :8000.</p>
      )}
      {state === "done" && props.length === 0 && (
        <p className="text-sm text-muted">
          No rates for that player. Try a surname, or ingest data first.
        </p>
      )}

      {props.length > 0 && (
        <div className="overflow-x-auto border rule">
          <table className="w-full border-collapse font-mono text-xs">
            <thead>
              <tr className="border-b rule text-left text-muted">
                <th className="px-3 py-2 font-medium">Market</th>
                <th className="px-3 py-2 font-medium text-right">Line</th>
                <th className="px-3 py-2 font-medium text-right">Model P</th>
                <th className="px-3 py-2 font-medium text-right">E[x]</th>
                <th className="px-3 py-2 font-medium">Conf</th>
                <th className="px-3 py-2 font-medium" />
              </tr>
            </thead>
            <tbody>
              {props.map((p, i) => {
                const isSel = selected === p;
                return (
                  <tr
                    key={i}
                    className={`border-b rule row-hover cursor-pointer ${
                      isSel ? "bg-surface" : ""
                    }`}
                    onClick={() => setSelected(isSel ? null : p)}
                  >
                    <td className="px-3 py-2 text-text">{p.market}</td>
                    <td className="px-3 py-2 text-right text-muted">
                      {p.line ?? "—"}
                    </td>
                    <td className="px-3 py-2 text-right text-text">
                      {p.insufficient ? "—" : fmtNum(p.probability, 3)}
                    </td>
                    <td className="px-3 py-2 text-right text-muted">
                      {fmtNum(p.expected, 2)}
                    </td>
                    <td className={`px-3 py-2 ${confidenceClass(p.confidence)}`}>
                      {p.confidence}
                    </td>
                    <td className="px-3 py-2 text-right text-signal">
                      {p.insufficient ? "" : isSel ? "▾" : "Flag value"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {selected && !selected.insufficient && (
        <ValueWorkbench
          key={`${selected.market}:${selected.line ?? ""}:${selected.selection}`}
          player={player.trim()}
          opponent={opponent.trim() || undefined}
          prop={selected}
        />
      )}
    </div>
  );
}

function ValueWorkbench({
  player,
  opponent,
  prop,
}: {
  player: string;
  opponent?: string;
  prop: Prop;
}) {
  const [over, setOver] = useState("");
  const [under, setUnder] = useState("");
  const [result, setResult] = useState<ValueResult | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "error">("idle");

  async function assess() {
    const o = parseFloat(over);
    if (!o || o <= 1) return;
    setState("loading");
    try {
      const r = await api.value({
        player,
        market: prop.market,
        over_odds: o,
        under_odds: under ? parseFloat(under) : undefined,
        line: prop.line ?? undefined,
        opponent,
        explain: true,
      });
      setResult(r);
      setState("idle");
    } catch {
      setState("error");
    }
  }

  return (
    <div className="mt-4 border rule bg-surface p-4">
      <div className="mb-3 font-mono text-[11px] uppercase tracking-widest text-muted">
        Value — {prop.market}
        {prop.line !== null ? ` @ ${prop.line}` : ""} · {prop.selection}
      </div>

      <div className="flex flex-wrap items-end gap-2">
        <Field label="Paddy Power (Over/Yes)">
          <input
            value={over}
            onChange={(e) => setOver(e.target.value)}
            placeholder="e.g. 1.90"
            inputMode="decimal"
            className="w-28 border rule bg-base px-2 py-1 font-mono text-sm text-text"
          />
        </Field>
        <Field label="Complement (Under/No) — de-vigs">
          <input
            value={under}
            onChange={(e) => setUnder(e.target.value)}
            placeholder="optional"
            inputMode="decimal"
            className="w-28 border rule bg-base px-2 py-1 font-mono text-sm text-text"
          />
        </Field>
        <button
          onClick={assess}
          className="border rule px-4 py-1.5 font-mono text-sm text-signal row-hover"
        >
          Assess
        </button>
      </div>

      {state === "loading" && <p className="mt-3 text-sm text-muted">Assessing…</p>}
      {state === "error" && (
        <p className="mt-3 text-sm text-negative">Could not assess this market.</p>
      )}

      {result && (
        <div className="mt-4">
          <EdgeMeter
            modelProb={result.model_probability}
            bookProb={result.fair_probability}
            label={result.devigged ? "model vs fair (de-vigged)" : "model vs implied (single-sided)"}
          />
          <div className="mt-3 grid grid-cols-2 gap-x-6 gap-y-1 font-mono text-xs md:grid-cols-4">
            <Stat label="Edge" value={`${result.edge >= 0 ? "+" : ""}${(result.edge * 100).toFixed(1)}pt`} accent={result.is_value} />
            <Stat label="EV/unit" value={`${result.ev_per_unit >= 0 ? "+" : ""}${result.ev_per_unit.toFixed(3)}`} accent={result.is_value} />
            <Stat label="PP odds" value={fmtOdds(result.decimal_odds)} />
            <Stat
              label="¼-Kelly stake"
              value={result.suggested_stake !== null ? result.suggested_stake.toFixed(2) : "set bankroll"}
            />
          </div>
          {result.summary && (
            <p className="mt-3 border-t rule pt-3 text-sm leading-relaxed text-text">
              {result.summary}
            </p>
          )}
          {result.notes.length > 0 && (
            <ul className="mt-2 space-y-0.5">
              {result.notes.map((n, i) => (
                <li key={i} className="font-mono text-[11px] text-muted">
                  · {n}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block font-mono text-[10px] uppercase tracking-wide text-muted">
        {label}
      </span>
      {children}
    </label>
  );
}

function Stat({ label, value, accent = false }: { label: string; value: string; accent?: boolean }) {
  return (
    <div>
      <div className="text-[10px] uppercase tracking-wide text-muted">{label}</div>
      <div className={accent ? "text-signal" : "text-text"}>{value}</div>
    </div>
  );
}
