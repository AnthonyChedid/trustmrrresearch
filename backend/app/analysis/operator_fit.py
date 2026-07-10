"""Buyer/operator fit score (spec §11).

Buyer profile (spec §2): Lebanon-based senior software engineer — Java, Python,
backend, APIs, databases, DevOps, AI/automation, Scrum — operating solo with
contractors, remote-only, preferring products over inventory/service business.
The score reflects actual operating requirements, not just category labels.
"""

from __future__ import annotations

from app.analysis.context import ScreeningContext
from app.analysis.scoring.engine import DimensionScore, clamp

HIGH_FIT_CATEGORIES = {
    "saas": 15, "analytics": 15, "developer-tools": 18, "devtools": 18, "api": 15,
    "automation": 15, "productivity": 12, "sales": 12, "marketing": 10, "ai": 8,
    "security": 10, "hr": 12, "recruiting": 12, "events": 10,
}  # fmt: skip

LOW_FIT_CATEGORIES = {
    "ecommerce": -10, "hardware": -25, "fintech": -15, "health": -20,
    "medical": -25, "media": -12, "community": -10, "gaming": -8, "crypto": -15,
}  # fmt: skip

BUYER_STACK = {
    "python", "django", "fastapi", "flask", "java", "spring", "postgresql", "mysql",
    "redis", "docker", "kubernetes", "aws", "gcp", "azure", "react", "nextjs",
    "typescript", "nodejs", "whatsapp-business-api",
}  # fmt: skip

SERVICE_HEAVY_KEYWORDS = (
    "done-for-you", "we manage", "managed service", "agency service", "consulting",
    "daily curation", "hand-crafted", "manually curated",
)  # fmt: skip


def score_operator_fit(ctx: ScreeningContext, weight: float) -> DimensionScore:
    raw = 55.0
    notes: list[str] = []
    category = (ctx.category or "").lower()

    if category in HIGH_FIT_CATEGORIES:
        pts = HIGH_FIT_CATEGORIES[category]
        raw += pts
        notes.append(f"+{pts}: {category} matches buyer's B2B/technical background")
    elif category in LOW_FIT_CATEGORIES:
        pts = LOW_FIT_CATEGORIES[category]
        raw += pts
        notes.append(f"{pts}: {category} is outside the buyer's operating mandate")
    elif not category:
        notes.append("category unknown — neutral")

    stack_overlap = ctx.tech_slugs & BUYER_STACK
    if stack_overlap:
        pts = min(len(stack_overlap) * 3, 12)
        raw += pts
        notes.append(
            f"+{pts:g}: tech stack overlaps buyer skills ({', '.join(sorted(stack_overlap))})"
        )
    elif ctx.tech_stack:
        raw -= 5
        notes.append("−5: stack has no overlap with buyer's core skills")

    blob = ctx.text_blob()
    if any(k in blob for k in SERVICE_HEAVY_KEYWORDS):
        raw -= 15
        notes.append("−15: appears to require ongoing manual service delivery")

    audience = (ctx.target_audience or "").lower()
    if audience == "b2b":
        raw += 5
        notes.append("+5: B2B — buyer can run founder-led sales; no consumer marketing needed")
    if (ctx.x_follower_count or 0) > 10000:
        raw -= 10
        notes.append("−10: revenue likely tied to seller's personal audience")
    if category == "media" or "newsletter" in blob:
        raw -= 8
        notes.append("−8: content production is not the buyer's leverage")
    if category == "ai":
        notes.append("note: buyer has AI/automation experience — can maintain model pipelines")
        raw += 4

    subs = ctx.snap.active_subscriptions
    mrr_usd = (ctx.snap.mrr_cents or 0) / 100
    if subs is not None and subs > 0 and mrr_usd > 0:
        arpu = mrr_usd / subs
        if arpu > 500:
            raw -= 8
            notes.append("−8: high-ACV accounts usually expect hands-on enterprise sales")

    return DimensionScore(
        key="operator_fit",
        weight=weight,
        raw_score=round(clamp(raw), 2),
        formula="base 55 + category fit + stack overlap − service/brand/enterprise-sales "
        "requirements",
        inputs={
            "category": ctx.category,
            "stack_overlap": sorted(stack_overlap),
            "x_follower_count": ctx.x_follower_count,
        },
        notes=notes,
    )
