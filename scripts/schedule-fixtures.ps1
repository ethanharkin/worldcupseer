# Register (or remove) a Windows Scheduled Task that refreshes WC fixture
# statuses/scores every N minutes by running scripts/refresh-fixtures.ps1.
#
# The task hits ONLY API-Football (1 paid request per run, budget-guarded) and
# never the free-limited Odds API. At the default 30-minute cadence that's ~48
# requests/day, well under API_FOOTBALL_DAILY_BUDGET (default 90).
#
# Set up:   powershell -ExecutionPolicy Bypass -File .\scripts\schedule-fixtures.ps1
# Cadence:  ... -IntervalMinutes 60
# Remove:   ... -Unregister
# Runs as the current user when logged on; no admin rights required.

param(
  [int]$IntervalMinutes = 30,
  [switch]$Unregister
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$refresh = Join-Path $root "scripts\refresh-fixtures.ps1"
$taskName = "worldcupseer-fixtures-refresh"

# Clear any existing task first (idempotent).
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing) {
  Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
  Write-Host "Removed existing task '$taskName'." -ForegroundColor Yellow
}

if ($Unregister) {
  Write-Host "Done - schedule removed." -ForegroundColor Green
  return
}

if (-not (Test-Path $refresh)) {
  Write-Host "refresh-fixtures.ps1 not found at $refresh" -ForegroundColor Red
  exit 1
}

$argString = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$refresh`""
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $argString
$trigger = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes)

$settingsParams = @{
  StartWhenAvailable        = $true
  AllowStartIfOnBatteries   = $true
  DontStopIfGoingOnBatteries = $true
  ExecutionTimeLimit        = (New-TimeSpan -Minutes 5)
  MultipleInstances         = "IgnoreNew"
}
$settings = New-ScheduledTaskSettingsSet @settingsParams
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

$registerParams = @{
  TaskName    = $taskName
  Action      = $action
  Trigger     = $trigger
  Settings    = $settings
  Principal   = $principal
  Description = "Refresh worldcupseer WC fixture statuses/scores from API-Football every $IntervalMinutes min (Odds API untouched)."
}
Register-ScheduledTask @registerParams | Out-Null

Write-Host "Registered '$taskName' - every $IntervalMinutes min." -ForegroundColor Green
Write-Host "Log: $root\data\refresh-fixtures.log" -ForegroundColor Gray
Write-Host "Remove with: powershell -ExecutionPolicy Bypass -File .\scripts\schedule-fixtures.ps1 -Unregister" -ForegroundColor Gray
