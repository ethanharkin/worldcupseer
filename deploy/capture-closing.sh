#!/bin/sh
# Near-kickoff closing-line capture (Linux/container equivalent of
# scripts/capture-closing.ps1). DOES use the Odds API, but only for games inside
# the look-ahead window (0 credits otherwise). Output goes to the scheduler logs.
set -e
cd /app
echo "[$(date -u '+%Y-%m-%d %H:%M:%S')] capture-closing: start"
python cli.py event-odds --hours 0.5 --markets h2h,totals,btts || echo "  event-odds FAILED"
python cli.py capture-closing || echo "  capture-closing FAILED"
echo "[$(date -u '+%Y-%m-%d %H:%M:%S')] capture-closing: done"
