# TrustMRR Deal Screener

A local-first acquisition-analysis system for startups listed for sale on
[TrustMRR](https://trustmrr.com). It ingests every for-sale listing, screens
them with a deterministic quantitative model, enriches shortlisted candidates
with safe external research, and produces investment-committee-style memos —
tuned for a technical operator based in Lebanon targeting Lebanon, the GCC,
and global SaaS.

It behaves like a disciplined PE analyst protecting the buyer's capital:
verified facts, seller claims, calculated values, assumptions, and judgments
are always labelled; missing data is never silently treated as zero; and no
LLM ever touches a score or a ranking.

```
Dashboard (React) ──► FastAPI ──► SQLite / PostgreSQL
                          ▲
   trustmrr CLI ──────────┤
   sync → screen → research → memo → report
```

*Screenshot placeholder: `docs/img/dashboard.png` (Overview page),
`docs/img/detail.png` (score audit trail).*

## Quick start (no API keys needed)

```bash
# backend (Python 3.12 via uv)
cd backend && uv sync

# run the entire pipeline on bundled fixture data
uv run trustmrr run-all --fixtures

# inspect the results
uv run uvicorn app.main:app --port 8000        # API
cd ../frontend && npm install && npm run dev    # dashboard at http://localhost:5173
```

Reports land in `./reports/` (screening report, IC report, memos, CSV/JSON
exports).

## Live usage

1. Copy `.env.example` to `.env` and set `TRUSTMRR_API_KEY` (from your TrustMRR
   developer dashboard). Optional: `OPENAI_API_KEY` for narrative memo
   sections, `TAVILY_API_KEY`/`SERPAPI_API_KEY` for independent-source research.
2. Run migrations and the pipeline:

```bash
cd backend
uv run alembic upgrade head
uv run trustmrr sync --details      # full-sale universe + per-startup details
uv run trustmrr sync --limit 100 --no-details  # quick bounded live batch
uv run trustmrr screen              # deterministic scoring + red flags
uv run trustmrr research            # shortlist research (explicit action; rate-limited)
uv run trustmrr screen              # fold research evidence into confidence
uv run trustmrr memo <slug>         # memo for one company (budget-capped LLM)
uv run trustmrr report              # reports + exports
```

Or everything at once: `uv run trustmrr run-all`.

Other commands: `trustmrr sync --full` (all startups, not only for-sale),
`trustmrr sync --dry-run`, `trustmrr timeline <slug>` (snapshot change history),
`trustmrr export`.

## Environment variables

See `.env.example` for the full list. Key ones:

| Variable | Purpose | Default |
|---|---|---|
| `DATABASE_URL` | SQLite (default) or PostgreSQL | `sqlite:///./data/trustmrr.sqlite3` |
| `TRUSTMRR_API_KEY` | live sync (fixtures work without it) | — |
| `OPENAI_API_KEY` | optional LLM memo sections (preferred) | — |
| `ANTHROPIC_API_KEY` | optional LLM memo sections (fallback) | — |
| `TAVILY_API_KEY` / `SERPAPI_API_KEY` | optional search research | — |
| `LLM_MODEL` | LLM model id (OpenAI or `claude-*`) | `gpt-4o` |
| `LLM_MAX_COMPANIES_PER_RUN` / `LLM_MAX_TOKENS_PER_COMPANY` / `LLM_MAX_TOTAL_COST_USD` | hard cost caps | 20 / 8000 / 10 |
| `RESEARCH_SHORTLIST_SIZE` | companies researched per run | 20 |
| `TRUSTMRR_REQUESTS_PER_MINUTE` | client-side rate limit | 10 |

Secrets are read only from the environment, masked in logs, and never returned
by the API. For local runs, values in the repo-root `.env` take precedence over
inherited machine or shell variables; explicit `Settings(...)` values still take
highest priority. Never commit `.env`.

## Docker

```bash
docker compose up -d          # postgres + API (:8000) + dashboard (:5173)
```

The backend container runs `alembic upgrade head` on start. Postgres only:
`docker compose up -d postgres` with `DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/trustmrr`.

## Tests, lint, types

```bash
cd backend
uv run pytest          # 130+ unit/integration/e2e tests (no network, no keys)
uv run ruff check app tests
uv run mypy app        # strict
cd ../frontend
npm test -- --run && npm run build
```

`make test`, `make lint`, `make typecheck` wrap the same commands (see
`docs/DEVELOPMENT.md` for the Windows equivalents).

## Documentation

| Doc | Contents |
|---|---|
| `docs/ARCHITECTURE.md` | components, data flow, design decisions |
| `docs/SCORING_MODEL.md` | every formula, weight, and threshold |
| `docs/DATA_MODEL.md` | tables, field-status semantics, CSV columns |
| `docs/SECURITY.md` | SSRF guard, secrets, prompt-injection defenses |
| `docs/RESEARCH_METHOD.md` | evidence rules, source reliability, confidence |
| `docs/TRUSTMRR_API.md` | verified API surface and client behaviour |
| `docs/DEVELOPMENT.md` | local setup, Windows notes, common tasks |
| `docs/DEPLOYMENT.md` | Docker, PostgreSQL, backups |
| `docs/LIMITATIONS.md` | honest list of what this tool cannot tell you |

## Troubleshooting

- **`TRUSTMRR_API_KEY is not set`** — add it to `.env`, or use `--fixtures`.
- **Empty dashboard** — run `trustmrr sync` + `trustmrr screen` first; the API
  serves whatever the latest scoring run produced.
- **Nothing reaches "Buy"** — expected on a single snapshot: research
  confidence caps below the Buy bar until history or independent sources
  accumulate. Re-sync over several days or run research.
- **429s from TrustMRR** — the client honours `Retry-After`; lower
  `TRUSTMRR_REQUESTS_PER_MINUTE` if your tier is stricter.
- **Windows: `make` missing** — every target's raw command is listed in
  `docs/DEVELOPMENT.md`.

## Disclaimers

All valuations and returns are modelled scenarios under stated assumptions,
not forecasts. Deal structures are negotiation starting points, not legal
advice. Nothing here replaces diligence with primary evidence.
