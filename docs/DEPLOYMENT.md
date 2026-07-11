# Deployment

This is a local-first analyst tool. The supported "deployment" is your own
machine or a private single-user host — the API has no authentication layer
and must not be exposed publicly as-is.

## Docker Compose (recommended)

```bash
cp .env.example .env        # set TRUSTMRR_API_KEY etc.
docker compose up -d --build
```

Services:

- `postgres` (:5432) — postgres:16-alpine, volume `pgdata`.
- `backend` (:8000) — runs `alembic upgrade head` then uvicorn; reports and
  raw snapshots persist in the `appdata` volume; `config/scoring.yaml` is
  mounted read-only.
- `frontend` (:5173) — nginx serving the built dashboard, proxying `/api` to
  the backend.

Run pipeline commands inside the container:

```bash
docker compose exec backend trustmrr sync --details
docker compose exec backend trustmrr run-all
```

## Bare host with PostgreSQL

```bash
docker compose up -d postgres            # or any Postgres 14+
export DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/trustmrr
cd backend && uv run alembic upgrade head
uv run uvicorn app.main:app --port 8000
```

The same Alembic migrations run on SQLite and PostgreSQL (batch mode handles
SQLite's ALTER limitations).

## Scheduled syncs

History is the product — snapshot depth drives volatility metrics, timelines,
and confidence. A daily sync is enough:

```
# cron / Task Scheduler
cd /path/to/trustmrr/backend && uv run trustmrr sync --details && uv run trustmrr screen
```

Research (`trustmrr research`) and memos (`trustmrr memo`) stay manual by
design — they are the cost-bearing steps.

## Backups

Back up: the database (SQLite file or `pg_dump`), `data/raw/` (immutable
audit trail), and `reports/` if you annotate them. `config/scoring.yaml` and
`.env` are the only configuration.

## Hardening checklist before any shared hosting

- Put the API behind an authenticating reverse proxy.
- Restrict CORS origins in `app/main.py`.
- Keep research endpoints unexposed (they trigger outbound fetches).
- Rotate the TrustMRR/Anthropic keys used during development.
