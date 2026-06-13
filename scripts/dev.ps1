# One-command dev for Windows PowerShell: starts backend (:8000) + frontend (:3000).
# Usage:  ./scripts/dev.ps1   (from repo root)
# Stop with Ctrl-C; both child windows close with this script.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

$py = Join-Path $root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
  Write-Host "Backend venv not found. Run scripts/setup.ps1 first." -ForegroundColor Yellow
  exit 1
}

if (-not (Test-Path (Join-Path $root ".env"))) {
  Write-Host "No .env found — create it from .env.example and add your keys first." -ForegroundColor Yellow
  exit 1
}

# Resolve npm's real path — Start-Process doesn't apply PATHEXT, so "npm" alone
# fails to find npm.cmd on Windows.
$npm = (Get-Command npm -ErrorAction SilentlyContinue).Source
if (-not $npm) {
  Write-Host "npm not found on PATH. Install Node.js, then retry." -ForegroundColor Yellow
  exit 1
}

Write-Host "Starting backend on http://127.0.0.1:8000 ..." -ForegroundColor Green
$backend = Start-Process -PassThru -WorkingDirectory (Join-Path $root "backend") `
  $py -ArgumentList "-m", "uvicorn", "app.main:app", "--port", "8000"

Write-Host "Starting frontend on http://localhost:3000 ..." -ForegroundColor Green
$frontend = Start-Process -PassThru -WorkingDirectory (Join-Path $root "frontend") `
  $npm -ArgumentList "run", "dev"

Write-Host "Both running. Press Ctrl-C to stop." -ForegroundColor Cyan
try {
  Wait-Process -Id $frontend.Id
} finally {
  foreach ($p in @($backend, $frontend)) {
    if ($p -and -not $p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
  }
}
