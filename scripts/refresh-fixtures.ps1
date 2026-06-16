# Matchday refresh, run on a schedule during the tournament. In order:
#   1. fixtures            — refresh statuses/scores (marks games FT)
#   2. wc2026-player-stats — ingest per-player lines for newly-finished games and
#                            rebuild live 'wc2026' rates (the most direct form)
#   3. settle-bets         — auto-grade open bets (match + player props)
#
# Hits ONLY API-Football (budget-guarded) — NEVER the free-limited Odds API.
# wc2026-player-stats spends ~1 request per newly-finished fixture and 0 when
# nothing new finished (it skips already-ingested games); settle-bets is local.
#
# Usage (manual):  powershell -ExecutionPolicy Bypass -File .\scripts\refresh-fixtures.ps1
# Scheduling is set up by scripts/schedule-fixtures.ps1.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "backend\.venv\Scripts\python.exe"
$backend = Join-Path $root "backend"
$log = Join-Path $root "data\refresh-fixtures.log"

$stamp = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")

if (-not (Test-Path $py)) {
  Add-Content -Path $log -Value "$stamp  ERROR: venv python not found at $py"
  exit 1
}

Set-Location $backend

# Run one CLI command and return its most relevant summary line. Captures
# stdout+stderr together to avoid the native-stderr quirk in Windows PowerShell.
function Invoke-Cli([string]$label, [string[]]$cliArgs, [string]$match) {
  try {
    $out = & $py cli.py @cliArgs 2>&1 | Out-String
    $summary = ($out -split "`n" | Where-Object { $_ -match $match } | Select-Object -First 1).Trim()
    if (-not $summary) { $summary = ($out.Trim() -split "`n" | Select-Object -Last 1).Trim() }
    Add-Content -Path $log -Value "$stamp  [$label] $summary"
  } catch {
    Add-Content -Path $log -Value "$stamp  [$label] ERROR: $($_.Exception.Message)"
  }
}

Invoke-Cli "fixtures" @("fixtures") "Fixtures written"
Invoke-Cli "wc2026-players" @("wc2026-player-stats") "WC2026 player stats"
Invoke-Cli "settle-bets" @("settle-bets") "Bets settled"
