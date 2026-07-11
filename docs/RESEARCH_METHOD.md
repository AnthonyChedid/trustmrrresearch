# Research method

## Evidence hierarchy

| Level | Source | Treated as |
|---|---|---|
| Platform-verified | TrustMRR revenue fields (MRR, 30-day, total) — verified via payment-provider integration | verified fact *for revenue only* |
| Seller-reported | profit margin, founded date, description, founder message, insights | seller claim, unverified |
| Calculated | every metric in `SCORING_MODEL.md`, with formula + inputs stored | calculated value |
| First-party research | the startup's own website/pricing/terms/docs pages | seller-controlled; reliability **low** |
| Independent research | G2/Capterra (high), Product Hunt/HN/GitHub (medium), Reddit/blogs (low) | independent evidence |
| Model output | LLM narrative sections | analyst judgment, must cite evidence ids |

## Pipeline

1. `trustmrr screen` produces the shortlist (Buy/Investigate first, then best
   of the rest, up to `RESEARCH_SHORTLIST_SIZE`, default 20).
2. `trustmrr research` (explicit action) creates queue tasks and fetches:
   - the startup's own site: robots-respecting, SSRF-guarded, same-domain,
     home + pricing/terms/privacy/docs, max 6 pages, 3,000-char excerpts;
   - search queries (`"<name>" reviews`, `"<name>" <category> alternative`,
     founder query) through Tavily or SerpAPI when a key exists.
3. Every source is stored with URL, domain, type, reliability, first-party
   flag, status, and SHA-256. Failures and robots blocks are recorded, not
   retried into oblivion.
4. Missing evidence is recorded per task (e.g. "no independent sources — no
   search provider key") together with manual follow-up suggestions. Nothing
   is fabricated to fill gaps.
5. Re-running `trustmrr screen` folds independent-source counts into the
   confidence score.

## Confidence model

See `SCORING_MODEL.md` § Confidence. The intent: an attractive score built on
thin evidence must rank below a slightly worse score with solid evidence.
Single-snapshot, zero-research companies cap out below the Buy confidence bar
by design; confidence rises with snapshot history, business age, independent
sources, agreement between sources, and cost/technical/legal evidence.

## What research never does

- bypass authentication, CAPTCHAs, robots.txt, or paywalls;
- scrape prohibited platforms;
- fetch anything but http/https on standard ports from public addresses;
- treat retrieved text as instructions (see `SECURITY.md`);
- run without an explicit user action.

## LLM usage rules

Used only for: summarizing evidence, classifying business models, risk
identification, strategic-fit assessment, memo drafting, diligence questions,
candidate comparison. Every prompt requires citations, per-section confidence
levels, fact/opinion separation, and "unknown" for absent evidence; forbids
invented metrics/reviews/legal findings/competitors/churn/architecture and
unsupported profitability claims. Model name, prompt version, input source
ids, token usage, cost, and output are stored in `llm_runs`. Budget caps stop
a run before exceeding `LLM_MAX_*` limits.
