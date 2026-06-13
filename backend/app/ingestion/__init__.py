"""Ingestion layer.

Each source module pulls raw data, normalises it into the SQLite tables, stamps
`fetched_at` + `source`, and writes an `IngestionLog` row recording what happened
(including gaps and rate-limit stops). Nothing here invents values: a field the
source did not supply is stored as NULL, never zero.
"""
