"""The nine base scoring dimensions (MENA and operator-fit live in their own
modules). Each scorer returns a :class:`DimensionScore` whose ``raw_score`` is
``None`` when the inputs genuinely cannot support a judgement.

Formulas are documented in docs/SCORING_MODEL.md; keep both in sync.
"""

from __future__ import annotations

from app.analysis.context import ScreeningContext
from app.analysis.scoring.engine import DimensionScore, clamp, interpolate

SCRAPING_KEYWORDS = ("scrape", "scraping", "scraper", "bypass", "unofficial api")
WRAPPER_KEYWORDS = ("wrapper", "built on gpt", "built on chatgpt", "powered by openai")
AI_UPSTREAMS = {"openai-api", "replicate", "anthropic-api", "gemini-api", "stability-api"}
PLATFORM_HOSTED = {"beehiiv", "substack", "ghost", "notion", "airtable", "bubble"}
FRIENDLY_PROVIDERS = {"stripe", "paddle", "lemonsqueezy", "polar"}


def score_revenue_quality(ctx: ScreeningContext, weight: float) -> DimensionScore:
    """0.6 × recurring alignment + 0.4 × subscription support."""
    mrr_share = ctx.metrics.value("mrr_share_of_recent_revenue")
    subs = ctx.snap.active_subscriptions
    notes: list[str] = []
    parts: list[tuple[float, float]] = []  # (score, part_weight)
    if mrr_share is not None:
        alignment = clamp(100 - abs(1 - mrr_share) * 100)
        parts.append((alignment, 0.6))
        if mrr_share < 0.5:
            notes.append("large share of recent revenue is not recurring")
        if mrr_share > 1.2:
            notes.append("MRR exceeds recent revenue — possible reporting mismatch")
    if subs is not None:
        parts.append((min(subs / 150, 1) * 100, 0.4))
    raw = (
        round(sum(s * w for s, w in parts) / sum(w for _, w in parts), 2) if parts else None
    )
    return DimensionScore(
        key="revenue_quality",
        weight=weight,
        raw_score=raw,
        formula="0.6×(100−|1−MRR/rev30|×100) + 0.4×min(subs/150,1)×100 "
        "(renormalized over available parts)",
        inputs={"mrr_share_of_recent_revenue": mrr_share, "active_subscriptions": subs},
        notes=notes,
    )


def score_revenue_scale(ctx: ScreeningContext, weight: float) -> DimensionScore:
    """Log-scale mapping of MRR dollars: $100→0 … $50k+→100."""
    mrr_cents = ctx.snap.mrr_cents
    if mrr_cents is None:
        return DimensionScore(
            "revenue_scale", weight, None, "log10(MRR$) scaled between $100 and $50k", {}
        )
    mrr_usd = mrr_cents / 100
    import math

    raw = (
        0.0
        if mrr_usd <= 100
        else round(clamp((math.log10(mrr_usd) - 2) / (math.log10(50000) - 2) * 100), 2)
    )
    return DimensionScore(
        "revenue_scale",
        weight,
        raw,
        "clamp((log10(MRR$) − 2) ÷ (log10(50000) − 2)) × 100",
        {"mrr_usd": mrr_usd},
    )


def score_growth_quality(ctx: ScreeningContext, weight: float) -> DimensionScore:
    """Growth mapped to 0–100, discounted for tiny bases and very young businesses."""
    growth = ctx.snap.growth_mrr_30d if ctx.snap.growth_mrr_30d is not None else ctx.snap.growth_30d
    if growth is None:
        return DimensionScore(
            "growth_quality", weight, None, "piecewise map of 30d growth with base discounts", {}
        )
    base = interpolate(
        growth,
        [(-0.5, 5), (-0.1, 30), (0.0, 50), (0.05, 70), (0.1, 85), (0.3, 95), (1.0, 95)],
    )
    notes: list[str] = []
    mrr_usd = (ctx.snap.mrr_cents or 0) / 100
    if growth > 0.5 and mrr_usd < 1000:
        base *= 0.6
        notes.append("high growth from a very small MRR base — discounted 40%")
    age = ctx.metrics.value("business_age_months")
    if age is not None and age < 6:
        base *= 0.7
        notes.append("business younger than 6 months — growth evidence discounted 30%")
    consistency = ctx.metrics.value("growth_consistency")
    if consistency is not None:
        base = base * (0.7 + 0.3 * consistency)
        notes.append(f"adjusted by historical growth consistency {consistency:.2f}")
    return DimensionScore(
        "growth_quality",
        weight,
        round(clamp(base), 2),
        "interpolate(growth, [(-0.5,5),(-0.1,30),(0,50),(0.05,70),(0.1,85),(0.3,95)]) "
        "× small-base/young-age discounts × consistency factor",
        {"growth": growth, "mrr_usd": mrr_usd, "age_months": age, "consistency": consistency},
        notes,
    )


def score_profitability(ctx: ScreeningContext, weight: float) -> DimensionScore:
    margin = ctx.snap.profit_margin_last_30d
    if margin is None:
        return DimensionScore(
            "profitability",
            weight,
            None,
            "piecewise map of seller-reported profit margin",
            {},
            ["profit margin missing — cannot assess profitability"],
        )
    raw = interpolate(margin, [(-100, 0), (0, 5), (40, 40), (70, 75), (90, 95), (100, 95)])
    return DimensionScore(
        "profitability",
        weight,
        round(raw, 2),
        "interpolate(margin, [(0,5),(40,40),(70,75),(90,95)])",
        {"profit_margin_pct": margin},
        ["margin is seller-reported and unverified"],
    )


def score_valuation_attractiveness(ctx: ScreeningContext, weight: float) -> DimensionScore:
    multiple = ctx.metrics.value("price_to_annual_revenue")
    if multiple is None:
        return DimensionScore(
            "valuation_attractiveness",
            weight,
            None,
            "piecewise map of price ÷ annualized revenue",
            {},
            ["asking price or revenue missing"],
        )
    raw = interpolate(
        multiple, [(0.25, 95), (1.0, 85), (2.0, 65), (3.0, 45), (4.0, 30), (6.0, 15), (10.0, 5)]
    )
    notes: list[str] = []
    profit_multiple = ctx.metrics.value("price_to_annual_profit")
    if profit_multiple is not None and profit_multiple < 3:
        raw = clamp(raw + 5)
        notes.append("price under 3× seller-reported annual profit (+5)")
    return DimensionScore(
        "valuation_attractiveness",
        weight,
        round(raw, 2),
        "interpolate(rev multiple, [(0.25,95),(1,85),(2,65),(3,45),(4,30),(6,15),(10,5)]) "
        "+5 if profit multiple < 3",
        {"price_to_annual_revenue": multiple, "price_to_annual_profit": profit_multiple},
        notes,
    )


def score_customer_diversification(ctx: ScreeningContext, weight: float) -> DimensionScore:
    subs = ctx.snap.active_subscriptions
    basis = "active_subscriptions"
    notes: list[str] = []
    if subs is None:
        subs = ctx.snap.customers
        basis = "customers"
        if subs is not None:
            notes.append("subscriptions missing; using total customers as a weaker proxy")
    if subs is None:
        return DimensionScore(
            "customer_diversification",
            weight,
            None,
            "piecewise map of paying-relationship count",
            {},
            ["no subscription or customer counts available"],
        )
    raw = interpolate(
        float(subs), [(0, 5), (5, 20), (15, 35), (30, 50), (75, 70), (150, 85), (300, 95)]
    )
    return DimensionScore(
        "customer_diversification",
        weight,
        round(raw, 2),
        "interpolate(count, [(0,5),(5,20),(15,35),(30,50),(75,70),(150,85),(300,95)])",
        {basis: subs},
        notes,
    )


def score_business_maturity(ctx: ScreeningContext, weight: float) -> DimensionScore:
    age = ctx.metrics.value("business_age_months")
    rm = ctx.metrics.value("revenue_maturity_ratio")
    notes: list[str] = []
    if age is not None:
        raw = interpolate(age, [(0, 10), (3, 25), (6, 40), (12, 60), (24, 80), (48, 90)])
        if rm is not None:
            if rm >= 12:
                raw = clamp(raw + 10)
                notes.append("lifetime revenue ≥12 months of current scale (+10)")
            elif rm < 3:
                raw = clamp(raw - 15)
                notes.append("lifetime revenue under 3 months of current scale (−15)")
    elif rm is not None:
        raw = interpolate(rm, [(0, 10), (2, 15), (6, 35), (12, 55), (24, 70), (48, 85)])
        notes.append("founded date missing; maturity inferred from revenue history only")
    else:
        return DimensionScore(
            "business_maturity",
            weight,
            None,
            "age-months map, adjusted by revenue maturity ratio",
            {},
            ["neither founded date nor revenue maturity available"],
        )
    return DimensionScore(
        "business_maturity",
        weight,
        round(raw, 2),
        "interpolate(age_months, [(0,10),(3,25),(6,40),(12,60),(24,80),(48,90)]) "
        "±adjustments from revenue_maturity_ratio",
        {"age_months": age, "revenue_maturity_ratio": rm},
        notes,
    )


def score_operational_simplicity(ctx: ScreeningContext, weight: float) -> DimensionScore:
    raw = 70.0
    notes: list[str] = []
    if ctx.category is None:
        raw = 60.0
        notes.append("category unknown; starting from a lower baseline")
    if ctx.category in {"media", "community", "newsletter"}:
        raw -= 15
        notes.append("content/community products need continuous production (−15)")
    if (ctx.target_audience or "").lower() == "b2c":
        raw -= 10
        notes.append("B2C support volume tends to be higher (−10)")
    blob = ctx.text_blob()
    if "usage-based" in blob or "usage based" in blob:
        raw -= 5
        notes.append("usage-based pricing adds metering/billing complexity (−5)")
    if len(ctx.tech_stack) > 6:
        raw -= 5
        notes.append("large tech stack (−5)")
    if ctx.is_merchant_of_record:
        raw += 5
        notes.append("merchant-of-record handles sales tax (+5)")
    if (ctx.payment_provider or "").lower() in FRIENDLY_PROVIDERS:
        raw += 5
        notes.append("mainstream payment provider (+5)")
    if "paid" in ctx.channel_categories:
        raw -= 5
        notes.append("paid acquisition requires ongoing spend management (−5)")
    if ctx.tech_slugs & PLATFORM_HOSTED:
        raw -= 10
        notes.append("runs on a hosted platform the buyer does not control (−10)")
    return DimensionScore(
        "operational_simplicity",
        weight,
        round(clamp(raw), 2),
        "base 70 (60 if category unknown) with additive rule adjustments",
        {"category": ctx.category, "target_audience": ctx.target_audience},
        notes,
    )


def score_technical_provider_risk(ctx: ScreeningContext, weight: float) -> DimensionScore:
    """Higher score = lower technical/provider risk."""
    raw = 70.0
    notes: list[str] = []
    blob = ctx.text_blob()
    if any(k in blob for k in SCRAPING_KEYWORDS):
        raw -= 40
        notes.append("description indicates scraping / ToS-bypass dependency (−40)")
    if any(k in blob for k in WRAPPER_KEYWORDS):
        raw -= 15
        notes.append("appears to be a thin wrapper around an upstream model (−15)")
    ai_deps = ctx.tech_slugs & AI_UPSTREAMS
    if ai_deps:
        raw -= 15
        notes.append(f"single AI upstream dependency: {', '.join(sorted(ai_deps))} (−15)")
    platform_deps = ctx.tech_slugs & PLATFORM_HOSTED
    if platform_deps:
        raw -= 20
        notes.append(
            f"core product hosted on third-party platform: {', '.join(sorted(platform_deps))} (−20)"
        )
    provider = (ctx.payment_provider or "").lower()
    if provider == "stripe":
        raw += 10
        notes.append("Stripe: transfer possible but must be confirmed (+10)")
    elif provider in {"paddle", "lemonsqueezy", "polar"}:
        raw += 5
        notes.append("merchant-of-record provider simplifies transfer (+5)")
    elif provider == "revenuecat":
        raw -= 10
        notes.append("app-store subscriptions transfer poorly (−10)")
    elif not provider:
        raw -= 5
        notes.append("payment provider unknown (−5)")
    if "chrome-extension" in ctx.tech_slugs or "chrome extension" in blob:
        raw -= 10
        notes.append("browser-extension distribution is platform-dependent (−10)")
    return DimensionScore(
        "technical_provider_risk",
        weight,
        round(clamp(raw), 2),
        "base 70 with additive rule adjustments (higher = lower risk)",
        {"payment_provider": ctx.payment_provider, "tech_stack": sorted(ctx.tech_slugs)},
        notes,
    )
