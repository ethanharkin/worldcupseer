"""Probability models for prop bets.

Consistent framework across every prop:

    base rate  →  adjustment factors  →  distribution  →  probability

- Base rates come from ingested per-90 data (FBref / StatsBomb), never invented.
- Adjustment factors are derived from data (opponent strength, venue, minutes).
  Where the data for a factor is missing, the factor defaults to neutral (1.0)
  and is flagged `applied=False` — the absence is recorded, not hidden.
- Distributions are explicit (Poisson / sum-of-Poisson) with tested math.
- Every output carries a confidence band, the factor breakdown, and an
  `insufficient` flag so the UI can show "insufficient data" rather than a guess.

The LLM never enters this package. Numbers are produced here, from data.
"""
