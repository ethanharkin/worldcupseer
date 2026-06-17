#!/bin/sh
# Matchday refresh (Linux/container equivalent of scripts/refresh-fixtures.ps1).
# API-Football only — never the free-limited Odds API. Output goes to the
# scheduler container's logs (docker compose logs scheduler).
set -e
cd /app
echo "[$(date -u '+%Y-%m-%d %H:%M:%S')] refresh-fixtures: start"
python cli.py fixtures || echo "  fixtures FAILED"
python cli.py wc2026-player-stats || echo "  wc2026-player-stats FAILED"
python cli.py settle-bets || echo "  settle-bets FAILED"
echo "[$(date -u '+%Y-%m-%d %H:%M:%S')] refresh-fixtures: done"
