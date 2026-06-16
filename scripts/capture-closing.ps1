# Near-kickoff closing-line capture, run on a schedule. In order:
#   1. event-odds (imminent window only) — refresh prices for games about to start
#   2. capture-closing                   — snapshot the de-vigged close + CLV per bet
#
# This one DOES use The Odds API (free-limited) — that's unavoidable for a closing
# price — so it is a SEPARATE job from refresh-fixtures.ps1 (which stays Odds-free).
# event-odds only spends credits on games inside the look-ahead window (0 otherwise),
# at ~ markets x regions credits per game. Keep the window tight + cadence modest to
# stay inside the free tier. capture-closing itself makes no API calls.
#
# Usage (manual):  powershell -ExecutionPolicy Bypass -File .\scripts\capture-closing.ps1
# Scheduling is set up by scripts/schedule-closing.ps1.

param(
  [double]$WindowHours = 0.5,           # look-ahead: games kicking off within this
  [string]$Markets = "h2h,totals,btts"  # closing markets to refresh
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "backend\.venv\Scripts\python.exe"
$backend = Join-Path $root "backend"
$log = Join-Path $root "data\capture-closing.log"

$stamp = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")

if (-not (Test-Path $py)) {
  Add-Content -Path $log -Value "$stamp  ERROR: venv python not found at $py"
  exit 1
}

Set-Location $backend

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

Invoke-Cli "event-odds" @("event-odds", "--hours", "$WindowHours", "--markets", "$Markets") "Event-odds rows written"
Invoke-Cli "capture-closing" @("capture-closing") "Closing lines captured"
