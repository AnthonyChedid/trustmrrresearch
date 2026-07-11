# Limitations

Honest boundaries of what this system can tell you. Read before trusting any
verdict.

## Data limitations

- **The TrustMRR API is the only financial source.** Revenue (MRR, 30-day,
  lifetime) is platform-verified; *everything else* — profit margin, founded
  date, descriptions, reasons for sale — is seller-reported and unverified.
  A "Buy" here means "the verified revenue and stated terms look good";
  it never means "the business is as described".
- **No cost, churn, cohort, refund, or chargeback data exists in the API.**
  Payback and profitability numbers use the seller's margin or assumed
  margins, and are labelled accordingly. Real unit economics only emerge in
  diligence (Stripe screen-share, cost breakdown).
- **Customer concentration is a proxy** (`100 / active subscriptions`). One
  whale behind 200 subscriptions is invisible until you get a revenue-by-
  customer export.
- **History starts when you start syncing.** Volatility, growth consistency,
  and price-change metrics need ≥3 snapshots; a fresh install has none, so
  confidence is deliberately low at first.
- **Legal ownership is unknowable from the API.** Entity, IP assignment,
  domain ownership, provider transferability all remain diligence items; the
  system generates the questions but cannot answer them.

## Model limitations

- **Scores are heuristics, not truth.** The dimension formulas are documented,
  deterministic judgment calls; the weights are opinions you can (and should)
  tune in `config/scoring.yaml`.
- **Keyword-based rules have blind spots.** A scraping-dependent product that
  never says "scrape" in its description will not trigger T01; a false
  positive is possible when a listing merely *mentions* scraping. Rules flag
  for review — they do not adjudicate.
- **MENA and operator-fit scores encode one buyer profile** (Lebanon-based
  solo technical operator). They are not general market assessments.
- **Valuation scenarios are toy models**: constant monthly churn/growth/
  margin, no seasonality, no expansion revenue, no taxes, no transaction
  costs. Use them for relative comparison and negotiation framing, never as
  return projections.
- **Recommendation thresholds are calibrated to be conservative.** Expect
  many "Investigate" verdicts; the system prefers demanding evidence over
  optimistic Buys.

## Research & LLM limitations

- Without search-provider keys there are **no independent sources**, and
  confidence stays capped; first-party websites are seller-controlled and
  scored reliability-low.
- Search snippets are shallow evidence — a G2 title match is not diligence.
- LLM sections (when enabled) are drafting assistance over cited evidence;
  hallucination risk is mitigated (boundaries, citations, "unknown" rules,
  deterministic verdict) but not eliminated. Rule-based fallback sections are
  intentionally terse.
- The prompt-injection defenses are strong for a local tool but the research
  fetcher has a documented DNS-rebinding window (see `SECURITY.md`).

## Product limitations

- No PDF export (Markdown/HTML/CSV/JSON only) — deliberately skipped rather
  than shipped badly.
- The API has no auth; the dashboard is single-user local.
- Currency handling assumes USD end-to-end (matching the TrustMRR API).
- Sale-status transitions (sold/delisted) are inferred from the for-sale feed;
  a delisted startup simply stops updating unless you run `sync --full`.
- The public listing URL pattern (`trustmrr.com/{slug}`) is assumed, not
  documented — verify before publishing links.
