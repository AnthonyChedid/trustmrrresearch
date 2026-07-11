# Data model

SQLAlchemy 2 models in `backend/app/db/models.py`; migrations in
`backend/alembic/`. Money is stored as **integer USD cents** (as delivered by
the TrustMRR API); derived math uses `Decimal`. Timestamps are UTC.

## Tables

| Table | Purpose |
|---|---|
| `startups` | Current state per company (upsert by `slug`): identity, category, provider, stack, channels, insights, sale status, seller handles/messages. |
| `financial_snapshots` | **Append-only** financial history: one row per startup per sync with `field_status`, `validation_warnings`, and cached `calculated_metrics` (audit copy). Source values are never mutated. |
| `sync_runs` | One row per sync: mode, counts, errors, status. |
| `raw_responses` | Verbatim API responses (body + SHA-256 + rate-limit meta) linked to a run; mirrored to `data/raw/<ts>/`. Auth headers never stored. |
| `scoring_runs` | One row per screening: model version + full config snapshot. |
| `scores` | Per startup per run: full dimension breakdown (inputs/formula/weight/raw/weighted/notes), penalties, confidence components, verdict, reasons, change conditions, tier, ranks. |
| `red_flags` | Rule hits per startup per scoring run with evidence JSON. |
| `research_tasks` | Shortlist queue: status, sources fetched, missing evidence, manual follow-ups, cost/tokens. |
| `research_sources` | Fetched evidence: URL, domain, type, reliability, first-party flag, status, excerpt (untrusted data), SHA-256. |
| `analyst_findings` | Typed findings (`verified_fact / seller_claim / calculated / assumption / analyst_judgment / unknown`) with evidence refs. |
| `llm_runs` | Every LLM call: model, prompt version, input source ids, tokens, cost, output. |
| `investment_memos` | Versioned memos: 23 ordered sections (each tagged deterministic/llm/rule_based), verdict, valuation, deal structure, diligence questions, input snapshot ids. |
| `app_settings` | UI-editable non-secret overrides (scoring weights etc.), validated before save. |

## Field-status semantics (missing ≠ zero)

Every nullable numeric on a snapshot has an entry in `field_status`:

| Status | Meaning |
|---|---|
| `value` | real observed value (0 is a real value) |
| `missing` | the source provided nothing |
| `invalid` | provided but implausible (e.g. margin 140%) — value nulled, warning recorded |
| `not_applicable` | the data source does not offer this field (e.g. refunds) |
| `unverified` | present but seller-reported (e.g. profit margin, founded date) |

Validation warnings (stored per snapshot): out-of-bounds values, revenue
conflicts (total < recent, total < MRR), subscriptions > customers, for-sale
without price, invalid dates, and backwards-moving lifetime revenue between
snapshots (`snapshot_regression`).

## CSV exports — stable column contract

Changing these orders is a breaking change. `all_startups.csv`,
`ranked_startups.csv`, `shortlist.csv`, `rejected_startups.csv` share:

```
overall_rank, slug, name, category, country, sale_status, asking_price_usd,
mrr_usd, revenue_30d_usd, profit_margin, active_subscriptions, growth_mrr_30d,
revenue_multiple, business_age_months, overall_score, mena_score,
operator_fit_score, confidence_score, confidence_level, recommendation,
budget_tier, tier_rank, critical_flags, high_flags, payment_provider, website
```

`red_flags.csv`: `slug, name, rule_id, category, severity, message`.

`research_sources.json`: array of `{slug, url, domain, page_title, source_type,
reliability, is_first_party, status, retrieved_at, excerpt}`.

The dashboard's CSV export uses the same order minus `payment_provider`/`website`.

## Data retention

Everything is local. Raw responses accumulate in `data/raw/` (one directory
per sync) and in `raw_responses`; snapshots and scoring runs accumulate
indefinitely — that history *is* the product (timelines, volatility,
regression detection). Delete `data/` and the SQLite file to reset; no
personal data beyond public founder handles is stored.
