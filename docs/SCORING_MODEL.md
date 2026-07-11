# Scoring model (v1.0.0)

Everything here is implemented in `backend/app/analysis/` and configured by
`config/scoring.yaml`. Scores are 0–100. The LLM plays no part in any of it.

## Overall score

```
overall = Σ(weightᵢ × rawᵢ) / Σ(weightᵢ over available dimensions)
          − min(penalty_cap, missing_dimensions × penalty_per_missing)
```

Defaults: 2.0 points per missing dimension, capped at 10. A dimension is
"missing" when its inputs genuinely cannot support a judgment — it is excluded
from the weighted mean (not counted as zero) and penalized explicitly.

## Dimension weights (defaults — sum to 100)

| Dimension | Weight |
|---|---:|
| Revenue quality | 12 |
| Revenue & MRR scale | 8 |
| Growth quality | 8 |
| Profitability | 12 |
| Valuation attractiveness | 15 |
| Customer diversification | 8 |
| Business maturity | 8 |
| Operational simplicity | 7 |
| Technical & provider risk | 7 |
| Lebanon/MENA suitability | 8 |
| Buyer/operator fit | 7 |

## Dimension formulas

Piecewise-linear maps are written `interpolate(x, [(x₁,y₁), …])`.

- **Revenue quality** = `0.6×(100 − |1 − MRR/rev30|×100) + 0.4×min(subs/150,1)×100`,
  renormalized over whichever parts have data. Punishes MRR that diverges from
  actual recent revenue in either direction.
- **Revenue scale** = `clamp((log₁₀(MRR$) − 2) / (log₁₀(50000) − 2)) × 100`
  ($100 → 0, $50k+ → 100, log-scaled).
- **Growth quality** = `interpolate(growth, [(-0.5,5),(-0.1,30),(0,50),(0.05,70),(0.1,85),(0.3,95)])`
  × 0.6 if growth >50% on MRR < $1,000 (small base) × 0.7 if age < 6 months
  × `(0.7 + 0.3×consistency)` when ≥3 snapshots exist.
- **Profitability** = `interpolate(margin%, [(0,5),(40,40),(70,75),(90,95)])`.
  Margin is seller-reported → flagged unverified; missing → dimension missing.
- **Valuation attractiveness** = `interpolate(price/annualized rev, [(0.25,95),(1,85),(2,65),(3,45),(4,30),(6,15),(10,5)])`
  +5 if price < 3× seller-reported annual profit.
- **Customer diversification** = `interpolate(subs, [(0,5),(5,20),(15,35),(30,50),(75,70),(150,85),(300,95)])`;
  falls back to total customers (noted as weaker proxy).
- **Business maturity** = `interpolate(age_months, [(0,10),(3,25),(6,40),(12,60),(24,80),(48,90)])`
  +10 if lifetime revenue ≥ 12 months of current scale, −15 if < 3 months;
  revenue-maturity-only mapping when the founded date is missing.
- **Operational simplicity** = base 70 (60 if category unknown) with additive
  rules: content/community −15, B2C −10, usage-based pricing −5, stack >6 −5,
  merchant-of-record +5, mainstream provider +5, paid channels −5, hosted
  platform −10.
- **Technical & provider risk** (higher = safer) = base 70: scraping/bypass
  keywords −40, wrapper language −15, single AI upstream −15, platform-hosted
  logic −20, Stripe +10 / MoR provider +5 / RevenueCat −10 / unknown −5,
  browser-extension distribution −10.
- **MENA suitability** = base 35 + concrete signals (WhatsApp +18, Arabic/RTL
  +12, explicit GCC focus +12, hospitality/F&B +10, property/field-service +8,
  recruiting/HR +8, invoicing +6, events +6, agency/reseller +8, SME +6, GCC
  country +10, B2B +5 / B2C −5, MoR provider +5) − regulated keywords −20.
  **Capped at 50 when no concrete regional value proposition exists** — "can
  be translated to Arabic" is not an advantage. Stripe note: Lebanese entities
  are unsupported; a US/UK/UAE entity is required (recorded, never assumed
  solved).
- **Operator fit** = base 55 + category fit (devtools +18, saas/analytics/api
  +15, automation +15, hr/recruiting +12, productivity/sales +12 … ecommerce
  −10, medical −25, hardware −25) + stack overlap with the buyer's skills
  (+3 each, max 12) − service-heavy keywords −15 − seller audience >10k −10 −
  content production −8 − high-ACV enterprise sales −8; B2B +5; AI +4.

## Calculated metrics (all with stored formula + inputs)

annualized MRR/revenue/profit; price ÷ annualized revenue; price ÷ annualized
profit (unverified margin, flagged); price ÷ MRR (months); MRR share of recent
revenue; revenue per subscription / customer / visitor; pre-cost payback;
payback at 90/80/70/60/50% margins; concentration proxy `100/subs`; revenue
maturity `total/rev30`; subscription maturity `total/MRR`; business age;
MRR & revenue volatility (population CV, ≥3 snapshots); growth consistency
(share of non-negative MRR deltas, ≥3 snapshots); price-change history;
downside MRR `MRR×(1−bear churn)⁶` (labelled assumption); break-even price
`rev30 × margin × target payback` (labelled scenario). Metrics without inputs
report `unavailable` — never fabricated. Hand-checked in `tests/test_metrics.py`.

## Red flags

Rules in `analysis/red_flags.py` (severities: critical/high/medium/low/info).
Financial: F01 MRR vs lifetime (<3 months of scale; <2 → critical), F02 <4
months old, F03 sharp price change ≥20%, F04 growth from small base, F05
MRR↔rev30 mismatch, F06 missing/implausible margin, F07 few subs behind big
MRR, F08 annual-prepay dependence, F09 revenue volatility. Technical: T01
scraping/ToS bypass (critical), T02 single AI upstream, T03 platform-hosted
logic, T04 provider transfer risk. Legal/ops: L01 brand/domain mismatch, L02
founder-audience dependency, L03 regulated category, L04 sensitive data, L05
unknown country. Market: M01 young-AI novelty, M02 paid-only acquisition, M03
no repeatable channel, M04 over-priced without growth. Data quality: D01
revenue conflicts, D02 snapshot regression.

## Confidence (0–100, weighted components)

field completeness 25, snapshot depth 15, renewal periods 15, independent
sources 15, source agreement 10, cost evidence 10, technical evidence 5,
legal evidence 5. Levels: ≥70 high, ≥45 medium, ≥25 low, else unknown.
A single snapshot with no research deliberately cannot clear the Buy bar.

## Recommendation

- ≥2 critical flags → **Reject**. Overall < 40 → **Reject**. Multiple > 6× without
  growth → **Reject**.
- Any critical flag caps at **Investigate** (with the disproof condition recorded).
- **Buy** requires overall ≥ 70 AND confidence ≥ 55 AND a listed price AND ≤1
  high flag — plus the standing diligence conditions.
- Overall ≥ 60 → **Investigate** (reason-specific change conditions).
- Otherwise **Watch**.

Every verdict stores its reasons and the concrete evidence that would change it.

## Valuation scenarios

Monthly simulation over 36 months:
`MRR ← MRR×(1−churn+growth)`; `cash = MRR×(1−processing)×margin − opex − marketing`.
Outputs: 12/24/36-month cumulative cash, payback month, cash-on-cash, MOIC,
annualized IRR (bisection; `None` when the investment never returns), break-even
churn and margin (bisection), max rational price (largest price meeting the
target payback). Defaults: bear/base/bull churn 5%/3%/1.5%, growth −1%/+1%/+3%,
margin 65%/seller-capped-90%/90%, $150 fixed opex, 3.5% processing, 30-month
target. All labelled modelled scenarios.
