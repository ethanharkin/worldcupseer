# Refresh World Cup fixture statuses + scores from API-Football.
# Hits ONLY API-Football (1 request, guarded by API_FOOTBALL_DAILY_BUDGET) — it
# never touches the free-limited Odds API. Intended to run on a schedule during
# the tournament so the rail's NS/FT statuses and scores stay current.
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
try {
  # Capture stdout+stderr from the CLI without tripping the native-stderr quirk:
  # run it and collect output lines.
  $out = & $py cli.py fixtures 2>&1 | Out-String
  $summary = ($out -split "`n" | Where-Object { $_ -match "Fixtures written" } | Select-Object -First 1).Trim()
  if (-not $summary) { $summary = ($out.Trim() -split "`n" | Select-Object -Last 1) }
  Add-Content -Path $log -Value "$stamp  $summary"
} catch {
  Add-Content -Path $log -Value "$stamp  ERROR: $($_.Exception.Message)"
  exit 1
}
