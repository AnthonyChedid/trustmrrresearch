# Development

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (manages Python 3.12 automatically)
- Node.js 22+
- Docker (optional — PostgreSQL / containerized run)
- `make` optional; every raw command is listed below for Windows/PowerShell.

## Setup

| Task | make | Raw command |
|---|---|---|
| Install backend | `make install` | `cd backend && uv sync` |
| Install frontend | (same) | `cd frontend && npm install` |
| API dev server | `make api` | `cd backend && uv run uvicorn app.main:app --reload --port 8000` |
| Dashboard dev | `make web` | `cd frontend && npm run dev` |
| Backend tests | `make test-backend` | `cd backend && uv run pytest` |
| Frontend tests | `make test-frontend` | `cd frontend && npm test -- --run` |
| Lint | `make lint` | `cd backend && uv run ruff check app tests` |
| Types | `make typecheck` | `cd backend && uv run mypy app` |
| Migrations | `make migrate` | `cd backend && uv run alembic upgrade head` |
| New migration | `make revision m="msg"` | `cd backend && uv run alembic revision --autogenerate -m "msg"` |
| Pipeline (fixtures) | — | `cd backend && uv run trustmrr run-all --fixtures` |
| Frontend build | `make build` | `cd frontend && npm run build` |

Pre-commit hooks: `uv run pre-commit install` (ruff, whitespace, private-key
and `.env` guards).

## Project conventions

- Strict typing: `mypy --strict` on `app/` must stay clean.
- Ruff line length 100; typographic dashes allowed in user-facing strings.
- Money: integer cents in models, `Decimal` in analysis, floats only at the
  presentation edge.
- Every scoring/metric change updates `docs/SCORING_MODEL.md` and the
  hand-calculated tests together.
- Financial history is append-only — never write UPDATEs against
  `financial_snapshots` values.
- New red flags: add a `@rule` function + a fixture archetype that triggers it.

## Test layout

- `tests/test_metrics.py`, `test_scoring.py`, `test_valuation.py` — formulas
  vs hand-calculated values.
- `test_client.py` — mocked-transport API client (pagination, 429, retries).
- `test_sync.py`, `test_validation.py` — ingestion + data-quality rules.
- `test_screening.py` — archetype expectations over the fixture universe.
- `test_url_security.py`, `test_research.py` — SSRF + research pipeline +
  injection-as-data.
- `test_llm_memo.py` — budget guard, prompt boundaries, memo generation.
- `test_api.py` — FastAPI integration.
- `test_e2e.py` — the §25 end-to-end workflow.

Tests never touch the network and never require keys. Fixtures:
`tests/fixtures/trustmrr/startups.json` (13 archetypes incl. a
prompt-injection payload).

## Windows notes

- PowerShell: `copy .env.example .env`; use the Raw commands column above.
- The repo lives under OneDrive in the reference setup; if file-lock issues
  appear during `uv sync`, set `UV_LINK_MODE=copy`.
