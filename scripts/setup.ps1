# One-time setup for Windows PowerShell: venv + backend deps + frontend deps.
# Usage:  ./scripts/setup.ps1   (from repo root)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

Write-Host "Creating Python venv ..." -ForegroundColor Green
python -m venv (Join-Path $root "backend\.venv")
$py = Join-Path $root "backend\.venv\Scripts\python.exe"

Write-Host "Installing backend deps ..." -ForegroundColor Green
& $py -m pip install --upgrade pip
& $py -m pip install -r (Join-Path $root "backend\requirements.txt")

Write-Host "Installing frontend deps ..." -ForegroundColor Green
Push-Location (Join-Path $root "frontend")
npm install
Pop-Location

if (-not (Test-Path (Join-Path $root ".env"))) {
  Copy-Item (Join-Path $root ".env.example") (Join-Path $root ".env")
  Write-Host "Created .env from .env.example — add your API keys." -ForegroundColor Yellow
}

Write-Host "Setup complete. Run ./scripts/dev.ps1 to start." -ForegroundColor Cyan
