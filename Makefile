# worldcupseer — one-command dev. Works under Git Bash / WSL / make on Windows.
# On plain Windows PowerShell, use scripts/dev.ps1 instead.

PY := backend/.venv/Scripts/python.exe
PIP := backend/.venv/Scripts/pip.exe

.PHONY: help setup backend frontend dev test ingest-demo

help:
	@echo "make setup     - create venv, install backend + frontend deps"
	@echo "make dev       - run backend (:8000) + frontend (:3000) together"
	@echo "make backend   - run FastAPI only"
	@echo "make frontend  - run Next.js only"
	@echo "make test      - run backend unit tests"
	@echo "make ingest-demo - load StatsBomb World Cup calibration data (no API key)"

setup:
	python -m venv backend/.venv
	$(PIP) install --upgrade pip
	$(PIP) install -r backend/requirements.txt
	cd frontend && npm install

backend:
	cd backend && .venv/Scripts/python.exe -m uvicorn app.main:app --reload --port 8000

frontend:
	cd frontend && npm run dev

# Run both; backend in background, frontend in foreground. Ctrl-C stops frontend.
dev:
	cd backend && .venv/Scripts/python.exe -m uvicorn app.main:app --port 8000 & \
	cd frontend && npm run dev

test:
	cd backend && .venv/Scripts/python.exe -m pytest

ingest-demo:
	cd backend && .venv/Scripts/python.exe cli.py init-db
	cd backend && .venv/Scripts/python.exe cli.py statsbomb-list
