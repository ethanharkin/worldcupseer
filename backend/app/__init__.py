"""worldcupseer backend — local value-betting analysis for the 2026 World Cup.

Hard rule enforced throughout this package: no fabricated numbers. Every stored
probability or rate traces to a real source row stamped with `fetched_at`. The
LLM is used for language only, never as a source of numbers.
"""

__version__ = "0.1.0"
