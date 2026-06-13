"use client";

import { useEffect, useMemo, useState } from "react";
import { api, type Fixture, type Status } from "@/lib/api";
import { fmtKickoff } from "@/lib/format";
import { SourceBar } from "@/components/SourceBar";
import { FixtureRail } from "@/components/FixtureRail";
import { RatesPanel } from "@/components/RatesPanel";

export default function Home() {
  const [status, setStatus] = useState<Status | null>(null);
  const [fixtures, setFixtures] = useState<Fixture[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      try {
        const [st, fx] = await Promise.all([api.status(), api.fixtures()]);
        setStatus(st);
        setFixtures(fx);
        if (fx.length) setSelectedId(fx[0].id);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to reach backend");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const selected = useMemo(
    () => fixtures.find((f) => f.id === selectedId) ?? null,
    [fixtures, selectedId],
  );

  return (
    <div className="flex min-h-screen flex-col">
      {/* Header */}
      <header className="flex items-baseline justify-between border-b rule px-4 py-3">
        <div className="flex items-baseline gap-3">
          <h1 className="font-display text-xl font-extrabold tracking-tight text-text">
            worldcup<span className="text-signal">seer</span>
          </h1>
          <span className="font-mono text-[11px] uppercase tracking-widest text-muted">
            value terminal · 2026
          </span>
        </div>
        <span className="font-mono text-[11px] text-muted">
          {status ? `v${status.version}` : ""}
        </span>
      </header>

      {status && <SourceBar sources={status.sources} />}

      {/* Body: left rail + main panel */}
      <div className="flex flex-1 flex-col md:flex-row">
        <aside className="w-full shrink-0 border-b rule md:w-80 md:border-b-0 md:border-r">
          <div className="border-b rule px-4 py-2 font-mono text-[11px] uppercase tracking-widest text-muted">
            Fixtures
          </div>
          {loading ? (
            <p className="p-4 text-sm text-muted">Loading…</p>
          ) : error ? (
            <div className="p-4 text-sm">
              <p className="text-negative">Backend unreachable.</p>
              <p className="mt-2 text-muted">
                Start it with{" "}
                <code className="font-mono text-signal">make dev</code> (or run
                uvicorn on :8000), then reload.
              </p>
            </div>
          ) : (
            <FixtureRail
              fixtures={fixtures}
              selectedId={selectedId}
              onSelect={setSelectedId}
            />
          )}
        </aside>

        <main className="flex-1 p-4 md:p-6">
          {selected ? (
            <FixtureDetail fixture={selected} />
          ) : (
            <div className="max-w-prose">
              <h2 className="font-display text-2xl font-bold text-text">
                No match selected
              </h2>
              <p className="mt-3 leading-relaxed text-muted">
                This is the Phase 1 data shell. Once fixtures are ingested they
                appear in the left rail. The prop board, Edge Meter and Duel Cards
                arrive in later phases — they will only ever show numbers that trace
                to ingested data.
              </p>
              <div className="mt-8">
                <SectionLabel>Player rates (live data check)</SectionLabel>
                <RatesPanel />
              </div>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}

function FixtureDetail({ fixture }: { fixture: Fixture }) {
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <h2 className="font-display text-2xl font-bold text-text">
          {fixture.home_team?.name ?? "TBD"}
          <span className="px-2 text-muted">v</span>
          {fixture.away_team?.name ?? "TBD"}
        </h2>
        <span className="font-mono text-xs text-muted">
          updated {fixture.freshness.label}
        </span>
      </div>

      <dl className="mt-4 grid grid-cols-2 gap-x-8 gap-y-2 font-mono text-sm md:grid-cols-4">
        <Meta label="Kickoff" value={fmtKickoff(fixture.kickoff_utc)} />
        <Meta label="Round" value={fixture.round ?? "—"} />
        <Meta
          label="Venue"
          value={
            fixture.venue_name
              ? `${fixture.venue_name}${fixture.venue_city ? `, ${fixture.venue_city}` : ""}`
              : "—"
          }
        />
        <Meta label="Referee" value={fixture.referee ?? "—"} />
      </dl>

      <div className="mt-8">
        <SectionLabel>Prop board</SectionLabel>
        <div className="border rule bg-surface p-6 text-sm text-muted">
          <p className="leading-relaxed">
            The prop board (anytime scorer, shots, fouls, cards, corners) and its
            Edge Meter activate once the modelling and value layers land
            (Phases 2–4). Nothing is shown here until a probability traces to data.
          </p>
        </div>
      </div>

      <div className="mt-8">
        <SectionLabel>Player rates (live data check)</SectionLabel>
        <RatesPanel />
      </div>
    </div>
  );
}

function Meta({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-[11px] uppercase tracking-wide text-muted">{label}</dt>
      <dd className="text-text">{value}</dd>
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
