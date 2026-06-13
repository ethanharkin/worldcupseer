/**
 * The signature element. A horizontal gauge showing model probability vs the
 * de-vigged bookmaker probability, with the gap as the hero visual. The amber
 * `signal` fill appears ONLY when there is real +EV (model > book).
 *
 * Built now; wired to live model+odds in the value layer (Phase 4). It never
 * renders invented numbers — callers pass real probabilities or nothing.
 */
export function EdgeMeter({
  modelProb,
  bookProb,
  label,
}: {
  modelProb: number;
  bookProb: number;
  label?: string;
}) {
  const edge = modelProb - bookProb;
  const isValue = edge > 0;
  const pct = (x: number) => `${(x * 100).toFixed(1)}%`;

  return (
    <div className="font-mono text-xs">
      {label && <div className="mb-1 text-muted">{label}</div>}
      <div className="relative h-6 w-full border rule bg-base">
        {/* Bookmaker (fair) probability marker. */}
        <div
          className="absolute top-0 bottom-0 w-px bg-text"
          style={{ left: `${bookProb * 100}%` }}
          aria-hidden
        />
        {/* Model probability fill — amber only when +EV. */}
        <div
          className={`edge-fill absolute top-0 bottom-0 left-0 ${
            isValue ? "bg-signal/30" : "bg-line/40"
          }`}
          style={{ width: `${modelProb * 100}%` }}
        />
      </div>
      <div className="mt-1 flex justify-between">
        <span className="text-muted">
          model <span className="text-text">{pct(modelProb)}</span>
        </span>
        <span className="text-muted">
          fair <span className="text-text">{pct(bookProb)}</span>
        </span>
        <span className={isValue ? "text-signal" : "text-negative"}>
          edge {edge >= 0 ? "+" : ""}
          {(edge * 100).toFixed(1)}pt
        </span>
      </div>
    </div>
  );
}
