# Register (or remove) a Windows Scheduled Task that captures closing lines + CLV
# for games about to kick off, by running scripts/capture-closing.ps1.
#
# Unlike the fixtures refresh, this DOES use The Odds API (free-limited) — capturing
# a closing price needs fresh odds. event-odds only spends on games inside the
# look-ahead window, so most ticks cost ~0; a tick with an imminent game costs
# ~ markets x regions credits for it. At 15-min cadence with a 30-min window each
# game's close is refreshed ~1-2x just before kickoff.
#
# Set up:   powershell -ExecutionPolicy Bypass -File .\scripts\schedule-closing.ps1
# Cadence:  ... -IntervalMinutes 20
# Remove:   ... -Unregister
# Runs as the current user when logged on; no admin rights required.

param(
  [int]$IntervalMinutes = 15,
  [switch]$Unregister
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$script = Join-Path $root "scripts\capture-closing.ps1"
$taskName = "worldcupseer-closing-capture"

$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing) {
  Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
  Write-Host "Removed existing task '$taskName'." -ForegroundColor Yellow
}

if ($Unregister) {
  Write-Host "Done - schedule removed." -ForegroundColor Green
  return
}

if (-not (Test-Path $script)) {
  Write-Host "capture-closing.ps1 not found at $script" -ForegroundColor Red
  exit 1
}

$argString = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $argString
$trigger = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes)

$settingsParams = @{
  StartWhenAvailable         = $true
  AllowStartIfOnBatteries    = $true
  DontStopIfGoingOnBatteries = $true
  ExecutionTimeLimit         = (New-TimeSpan -Minutes 5)
  MultipleInstances          = "IgnoreNew"
}
$settings = New-ScheduledTaskSettingsSet @settingsParams
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

$registerParams = @{
  TaskName    = $taskName
  Action      = $action
  Trigger     = $trigger
  Settings    = $settings
  Principal   = $principal
  Description = "Capture WC closing lines + CLV near kickoff every $IntervalMinutes min (uses The Odds API on imminent games only)."
}
Register-ScheduledTask @registerParams | Out-Null

Write-Host "Registered '$taskName' - every $IntervalMinutes min." -ForegroundColor Green
Write-Host "Log: $root\data\capture-closing.log" -ForegroundColor Gray
Write-Host "Remove with: powershell -ExecutionPolicy Bypass -File .\scripts\schedule-closing.ps1 -Unregister" -ForegroundColor Gray
