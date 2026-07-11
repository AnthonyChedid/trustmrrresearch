# TrustMRR API integration

Verified against the official docs (`https://trustmrr.com/docs/api`,
fetched 2026-07-10). If TrustMRR changes the API, update
`backend/app/trustmrr/schemas.py` and this file together.

## Surface

- Base URL: `https://trustmrr.com/api/v1`
- Auth: `Authorization: Bearer tmrr_…` (key from the TrustMRR developer
  dashboard, supplied via `TRUSTMRR_API_KEY`)
- Rate limits: 10 req/min (standard) / 30 (premium); headers
  `X-RateLimit-Limit/-Remaining/-Reset`; 429 with `Retry-After`
- Envelope: `{"data": …, "meta": {total, page, limit, hasMore}}`
- Errors: 400/401/404/429/500

### `GET /startups`

Params: `page` (1-based), `limit` (min 1, **max 10**), `sort`
(`revenue-desc|revenue-asc|price-desc|price-asc|multiple-asc|multiple-desc|
growth-desc|growth-asc|listed-desc|listed-asc|best-deal`), `onSale`
("true"/"false" strings), `category`, `xHandle`, `minRevenue`/`maxRevenue`
(30-day revenue, **USD cents**), `minMrr`/`maxMrr`, `minGrowth`/`maxGrowth`
(decimal), `minPrice`/`maxPrice`.

### `GET /startups/{slug}`

All list fields plus `domainRating`, `xFollowerCount`, `isMerchantOfRecord`,
`founderMessage` (seller note when on sale), `startupInsights{valueProposition,
problemSolved, pricingModel, targetPersona, businessType, estimatedUserCount}`,
`techStack[]{slug, category}`, `marketingChannels[]{slug, category}`,
`cofounders[]{xHandle, xName}`.

## Semantics we rely on

- **All money fields are integer USD cents** (`revenue.last30Days`,
  `revenue.mrr`, `revenue.total`, `askingPrice`). Stored as-is; converted to
  Decimal dollars only in analysis.
- Revenue fields are platform-verified through the payment provider; margins,
  founded dates, and text are seller inputs (→ `unverified` status).
- `multiple` ≈ askingPrice / (last30Days × 12); we recompute it ourselves and
  never trust the delivered value for scoring.
- `slug` is the stable natural key; public listing URL assumed
  `https://trustmrr.com/{slug}` (verify when linking externally).

## Client behaviour (`app/trustmrr/client.py`)

- Client-side request spacing at `TRUSTMRR_REQUESTS_PER_MINUTE` (default 10).
- Tenacity retries (5 attempts, exponential 1–60s) on 429/5xx/transport
  errors; 429 honours `Retry-After` exactly; 4xx never retried.
- Timeouts from `REQUEST_TIMEOUT_SECONDS`; `limit` clamped to the documented
  max of 10; unknown `sort` values rejected client-side.
- Pagination iterates until `meta.hasMore` is false.
- Every response is archived raw (disk + DB + SHA-256) before normalization;
  schema drift is tolerated (`extra="allow"`) and logged as warnings instead
  of crashing the sync.

## Fields the spec wants that the API does not provide

Refunds, chargebacks, cohort retention, churn, seller legal entity, costs.
These surface as `not_applicable`/missing, feed the confidence penalty, and
generate diligence questions — they are never estimated silently.

## Fixture mode

`trustmrr sync --fixtures` (and `run-all --fixtures`) serves
`backend/tests/fixtures/trustmrr/startups.json` (13 archetype listings)
through the same client interface, exercising pagination and the entire
pipeline with no key and no network.
