# TrustMRR Deal Screener — task runner.
# Windows users without `make`: every target's underlying command is listed in
# docs/DEVELOPMENT.md and works verbatim in PowerShell.

.PHONY: install dev api web test test-backend test-frontend lint typecheck \
        migrate revision sync screen research report run-all export build docker-up docker-down

install:
	cd backend && uv sync
	cd frontend && npm install

dev: api

api:
	cd backend && uv run uvicorn app.main:app --reload --port 8000

web:
	cd frontend && npm run dev

test: test-backend test-frontend

test-backend:
	cd backend && uv run pytest

test-frontend:
	cd frontend && npm test -- --run

lint:
	cd backend && uv run ruff check app tests

typecheck:
	cd backend && uv run mypy app

migrate:
	cd backend && uv run alembic upgrade head

revision:
	cd backend && uv run alembic revision --autogenerate -m "$(m)"

sync:
	cd backend && uv run trustmrr sync --details

screen:
	cd backend && uv run trustmrr screen

research:
	cd backend && uv run trustmrr research

report:
	cd backend && uv run trustmrr report

run-all:
	cd backend && uv run trustmrr run-all

export:
	cd backend && uv run trustmrr export

build:
	cd frontend && npm run build

docker-up:
	docker compose up -d --build

docker-down:
	docker compose down
