# Architecture

## Components

```
frontend/  React 18 + TS + Vite + Tailwind 4 + TanStack Query/Table + Recharts
backend/
  app/trustmrr/   API client, fixture client, sync service, timeline
  app/quality/    validation & field-status rules (§ data quality)
  app/analysis/   metrics, scoring engine, red flags, MENA, operator fit,
                  confidence, rankings, recommendation, valuation,
                  deal structures, diligence, screening orchestrator
  app/research/   SSRF-guarded fetcher, website adapter, search providers,
                  research queue/pipeline
  app/llm/        provider abstraction (OpenAI/Anthropic/mock), budget guard,
                  versioned prompts, memo generator
  app/reports/    Markdown/HTML/CSV/JSON report + export generation
  app/api/        FastAPI routers for the dashboard
  app/cli.py      Typer CLI (sync/screen/research/memo/report/export/run-all/timeline)
  app/db/         SQLAlchemy 2 models, session, Alembic migrations
config/scoring.yaml  weights, tiers, thresholds — editable without code changes
```

## Data flow

```
TrustMRR API ──► SyncService ──► raw JSON archive (data/raw/<ts>/ + raw_responses)
                     │
                     ├─► startups (current state, upsert by slug)
                     └─► financial_snapshots (append-only history + field_status
                                              + validation_warnings)
                                    │
ScreeningService ◄──────────────────┘
  metrics → 11 dimension scores → weighted overall (missing-data penalty)
  red-flag rules → confidence components → verdict + change conditions
  → scores + red_flags rows (per scoring_run, never overwritten)
                                    │
ResearchService (explicit CLI action)
  shortlist → website (robots+SSRF-guarded) + search providers
  → research_sources (excerpts stored as untrusted data)
  → next screening run folds independent-source counts into confidence
                                    │
MemoService
  deterministic sections from DB + optional LLM judgment sections
  (evidence pack with untrusted boundaries, budget-capped) → investment_memos
                                    │
ReportService ─► reports/ (MD/HTML/CSV/JSON + investment_memos/)
FastAPI ─► dashboard (overview, table, detail, compare, research, settings)
```

## Key design decisions

1. **Append-only financial history.** Every sync writes a new
   `financial_snapshots` row; raw API responses are archived to disk and DB
   with SHA-256. Nothing financial is ever mutated — the timeline and
   regression warnings are diffs over snapshots.
2. **Missing ≠ zero.** Every nullable metric carries a `FieldStatus`
   (`value | missing | invalid | not_applicable | unverified`). Metric
   functions return availability + formula + inputs; unavailable metrics are
   reported as such, never fabricated.
3. **Deterministic screen; LLM quarantined.** Scores, rankings, red flags,
   verdicts, valuations, and deal structures are pure functions of the data
   and `config/scoring.yaml`. The LLM only drafts narrative memo sections from
   a cited evidence pack and cannot change the verdict.
4. **Trust levels are explicit.** TrustMRR platform-verifies revenue via the
   payment provider → `verified` for revenue fields only. Margins, founded
   dates, descriptions, founder messages → seller claims (`unverified`).
   Research excerpts → untrusted data behind prompt boundaries.
5. **Graceful degradation.** No TrustMRR key → fixture mode. No search keys →
   first-party research only, missing evidence recorded. No OpenAI/Anthropic key
   → rule-based memo sections clearly labelled. Everything still runs end-to-end.
6. **Auditability of every number.** Each dimension score persists inputs,
   formula, weight, raw, weighted, notes; each metric persists formula and
   inputs; each verdict persists reasons and change conditions; each scoring
   run snapshots the config it used.
7. **SQLite default, PostgreSQL supported.** Same models/migrations for both
   (portable types, batch-mode Alembic). SQLite keeps the local loop
   zero-setup; Postgres via docker compose for durability.

## Scoring pipeline detail

See `SCORING_MODEL.md`. Order per company: calculated metrics → 11 dimension
scorers (each may return "not scorable") → weighted mean over available
dimensions, renormalized → explicit missing-data penalty → red flags →
confidence components → recommendation thresholds (critical flags cap or
downgrade the verdict) → budget-tier assignment → ranks.

## Extension points

- `StartupSource` protocol: live client and fixture client are interchangeable;
  another marketplace adapter would slot in the same way.
- `SearchProvider` protocol: Tavily/SerpAPI today; any provider returning
  `SearchResult`s plugs in.
- `LLMProvider` protocol: OpenAI (primary), Anthropic, and mock today.
- Red flags: append a `@rule` function in `analysis/red_flags.py`.
- Weights/tiers/thresholds: edit `config/scoring.yaml` or the Settings UI
  (stored as DB overrides, validated before saving).
