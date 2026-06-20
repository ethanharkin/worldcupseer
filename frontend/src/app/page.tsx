"use client";

import { useEffect, useState } from "react";
import {
  api,
  type Fixture,
  type StatsbombMatch,
  type Status,
} from "@/lib/api";
import { SourceBar } from "@/components/SourceBar";
import { FixtureRail } from "@/components/FixtureRail";
import { DuelCards } from "@/components/DuelCards";
import { PropBoard } from "@/components/PropBoard";
import { OddsPanel } from "@/components/OddsPanel";
import { MarketEdges } from "@/components/MarketEdges";
import { ModelBoard } from "@/components/ModelBoard";
import { PlayerBoard } from "@/components/PlayerBoard";
import { Glossary } from "@/components/Glossary";
import { BetLog } from "@/components/BetLog";
import { Calibration } from "@/components/Calibration";
import { BracketView } from "@/components/BracketView";

export default function Home() {
  const [status, setStatus] = useState<Status | null>(null);
  const [fixtures, setFixtures] = useState<Fixture[]>([]);
  const [matches, setMatches] = useState<StatsbombMatch[]>([]);
  const [selectedMatch, setSelectedMatch] = useState<StatsbombMatch | null>(null);
  const [selectedFixture, setSelectedFixture] = useState<Fixture | null>(null);
  const [view, setView] = useState<"live" | "wc2022">("live");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [showGlossary, setShowGlossary] = useState(false);
  const [showBetLog, setShowBetLog] = useState(false);
  const [showCalibration, setShowCalibration] = useState(false);
  const [showBracket, setShowBracket] = useState(false);
  // On phones the rail and detail can't sit side by side, so we show one at a
  // time: the match list, or the selected match's detail (with a Back button).
  // On md+ both are always visible and this is ignored.
  const [mobileView, setMobileView] = useState<"list" | "detail">("list");

  useEffect(() => {
    (async () => {
      try {
        const [st, fx, ms] = await Promise.all([
          api.status(),
          api.fixtures().catch(() => [] as Fixture[]),
          api.statsbombMatches().catch(() => [] as StatsbombMatch[]),
        ]);
        setStatus(st);
        setFixtures(fx);
        setMatches(ms);
        if (fx.length) setSelectedFixture(fx[0]);
        if (ms.length) setSelectedMatch(ms[0]);
        setView(fx.length ? "live" : "wc2022");
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to reach backend");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const hasLive = fixtures.length > 0;
  const hasWc = matches.length > 0;

  return (
    <div className="flex min-h-screen flex-col">
      <header className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-2 border-b rule px-4 py-3">
        <div className="flex items-baseline gap-3">
          <h1 className="font-display text-xl font-extrabold tracking-tight text-text">
            worldcup<span className="text-signal">seer</span>
          </h1>
          <span className="hidden font-mono text-[11px] uppercase tracking-widest text-muted sm:inline">
            value terminal · 2026
          </span>
        </div>
        <div className="flex flex-wrap items-baseline gap-2">
          <button
            onClick={() => setShowBracket(true)}
            className="border rule px-2 py-1 font-mono text-[11px] uppercase tracking-wide text-muted row-hover"
          >
            Bracket
          </button>
          <button
            onClick={() => setShowBetLog(true)}
            className="border rule px-2 py-1 font-mono text-[11px] uppercase tracking-wide text-signal row-hover"
          >
            Bet log
          </button>
          <button
            onClick={() => setShowCalibration(true)}
            className="border rule px-2 py-1 font-mono text-[11px] uppercase tracking-wide text-muted row-hover"
          >
            Calibration
          </button>
          <button
            onClick={() => setShowGlossary(true)}
            className="border rule px-2 py-1 font-mono text-[11px] uppercase tracking-wide text-muted row-hover"
          >
            Glossary
          </button>
          <span className="font-mono text-[11px] text-muted">
            {status ? `v${status.version}` : ""}
          </span>
        </div>
      </header>

      {showGlossary && <Glossary onClose={() => setShowGlossary(false)} />}
      {showBetLog && <BetLog onClose={() => setShowBetLog(false)} />}
      {showCalibration && (
        <Calibration onClose={() => setShowCalibration(false)} />
      )}
      {showBracket && <BracketView onClose={() => setShowBracket(false)} />}

      {status && <SourceBar sources={status.sources} />}

      <div className="flex flex-1 flex-col md:flex-row">
        <aside
          className={`${
            mobileView === "detail" ? "hidden md:block" : "block"
          } w-full shrink-0 border-b rule md:w-80 md:border-b-0 md:border-r`}
        >
          <div className="flex items-center gap-2 border-b rule px-3 py-2">
            {hasLive && (
              <RailTab
                label={`Fixtures · ${fixtures.length}`}
                active={view === "live"}
                onClick={() => setView("live")}
              />
            )}
            {hasWc && (
              <RailTab
                label="WC2022 · duels"
                active={view === "wc2022"}
                onClick={() => setView("wc2022")}
              />
            )}
            {!hasLive && !hasWc && (
              <span className="font-mono text-[11px] uppercase tracking-widest text-muted">
                No data
              </span>
            )}
          </div>
          {loading ? (
            <p className="p-4 text-sm text-muted">Loading…</p>
          ) : error ? (
            <div className="p-4 text-sm">
              <p className="text-negative">Backend unreachable.</p>
              <p className="mt-2 text-muted">
                Start it with <code className="font-mono text-signal">make dev</code>,
                then reload.
              </p>
            </div>
          ) : view === "live" ? (
            <FixtureRail
              fixtures={fixtures}
              selectedId={selectedFixture?.id ?? null}
              onSelect={(id) => {
                setSelectedFixture(fixtures.find((f) => f.id === id) ?? null);
                setMobileView("detail");
              }}
            />
          ) : (
            <MatchRail
              matches={matches}
              selectedId={selectedMatch?.match_id ?? null}
              onSelect={(m) => {
                setSelectedMatch(m);
                setMobileView("detail");
              }}
            />
          )}
        </aside>

        <main
          className={`${
            mobileView === "detail" ? "block" : "hidden md:block"
          } min-w-0 flex-1 p-4 md:p-6`}
        >
          <button
            onClick={() => setMobileView("list")}
            className="mb-4 border rule px-3 py-1.5 font-mono text-[11px] uppercase tracking-wide text-signal row-hover md:hidden"
          >
            ← Matches
          </button>
          {view === "live" && selectedFixture ? (
            <FixtureView fixture={selectedFixture} />
          ) : view === "wc2022" && selectedMatch ? (
            <MatchView match={selectedMatch} live={hasLive} />
          ) : (
            <Empty />
          )}
        </main>
      </div>
    </div>
  );
}

function RailTab({
  label,
  active,
  onClick,
}: {
  label: string;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      className={`border rule px-2 py-1 font-mono text-[10px] uppercase tracking-wide row-hover ${
        active ? "bg-surface text-signal" : "text-muted"
      }`}
    >
      {label}
    </button>
  );
}

function MatchRail({
  matches,
  selectedId,
  onSelect,
}: {
  matches: StatsbombMatch[];
  selectedId: number | null;
  onSelect: (m: StatsbombMatch) => void;
}) {
  if (matches.length === 0)
    return (
      <p className="p-4 text-sm text-muted">
        No matches. StatsBomb open data may be unreachable.
      </p>
    );
  return (
    <ul className="divide-y rule">
      {matches.map((m) => (
        <li key={m.match_id}>
          <button
            onClick={() => onSelect(m)}
            className={`row-hover block w-full px-4 py-3 text-left ${
              m.match_id === selectedId ? "bg-surface" : ""
            }`}
          >
            <div className="font-display text-sm font-semibold text-text">
              {m.home}
              <span className="px-1 text-muted">v</span>
              {m.away}
            </div>
            <div className="mt-0.5 font-mono text-[11px] text-muted">{m.stage}</div>
          </button>
        </li>
      ))}
    </ul>
  );
}

function FixtureView({ fixture }: { fixture: Fixture }) {
  const home = fixture.home_team?.name ?? "TBD";
  const away = fixture.away_team?.name ?? "TBD";
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <h2 className="font-display text-2xl font-bold text-text">
          {home}
          <span className="px-2 text-muted">v</span>
          {away}
        </h2>
        <span className="font-mono text-xs text-muted">
          updated {fixture.freshness.label}
        </span>
      </div>

      <div className="mt-6">
        <SectionLabel>Match-market edges — model vs Paddy Power</SectionLabel>
        <MarketEdges fixtureId={fixture.id} />
      </div>

      <div className="mt-8">
        <SectionLabel>Model board — 1X2 · totals · BTTS</SectionLabel>
        <ModelBoard fixtureId={fixture.id} />
      </div>

      <div className="mt-8">
        <SectionLabel>Player board — scorers · foulers · cards</SectionLabel>
        <PlayerBoard fixtureId={fixture.id} />
      </div>

      <div className="mt-8">
        <SectionLabel>Bookmaker odds — de-vigged to fair</SectionLabel>
        <OddsPanel fixtureId={fixture.id} />
      </div>

      <div className="mt-8">
        <SectionLabel>Prop board + value</SectionLabel>
        <PropBoard defaultOpponent={away} />
      </div>
    </div>
  );
}

function MatchView({ match, live }: { match: StatsbombMatch; live: boolean }) {
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <h2 className="font-display text-2xl font-bold text-text">
          {match.home}
          <span className="px-2 text-muted">v</span>
          {match.away}
        </h2>
        <span className="font-mono text-xs text-muted">{match.stage}</span>
      </div>
      {!live && (
        <p className="mt-2 font-mono text-[11px] text-muted">
          Calibration data (WC 2022). Add an API-Football key for live 2026
          fixtures — the same boards apply.
        </p>
      )}

      <div className="mt-6">
        <SectionLabel>Duel cards — foul/card matchups</SectionLabel>
        <DuelCards matchId={match.match_id} />
      </div>

      <div className="mt-8">
        <SectionLabel>Prop board + value</SectionLabel>
        <PropBoard defaultOpponent={match.away} />
      </div>
    </div>
  );
}

function Empty() {
  return (
    <div className="max-w-prose">
      <h2 className="font-display text-2xl font-bold text-text">No match selected</h2>
      <p className="mt-3 leading-relaxed text-muted">
        Select a match from the rail to see positional duel cards and the prop
        board. Every number traces to ingested data; the Edge Meter only fills
        amber when there is real +EV against the price you enter.
      </p>
    </div>
  );
}

function SectionLabel({ children }: { children: React.ReactNode }) {
  return (
    <div className="mb-3 font-mono text-[11px] uppercase tracking-widest text-muted">
      {children}
    </div>
  );
}
