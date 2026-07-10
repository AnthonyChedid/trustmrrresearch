"""Lebanon / MENA suitability score (spec §10).

Principle: a high score requires a **concrete** regional value proposition
(WhatsApp-first workflows, Arabic content, GCC verticals, agency resale, local
invoicing...). "It could be translated into Arabic" is explicitly *not* a
regional advantage, so generic products cap at a moderate score.

Also encodes hard operational realities for a Lebanon-based buyer: Stripe does
not support Lebanese entities, so a Stripe business requires a foreign company
(US/UK/UAE) — feasible and common, but a real setup cost that must be noted,
never assumed away.
"""

from __future__ import annotations

from app.analysis.context import ScreeningContext
from app.analysis.scoring.engine import DimensionScore, clamp

# Concrete regional signals -> (points, reason)
CONCRETE_SIGNALS: list[tuple[tuple[str, ...], float, str]] = [
    (("whatsapp",), 18, "WhatsApp-first workflow — dominant business channel in MENA"),
    (("arabic", "rtl", "right-to-left"), 12, "existing Arabic/RTL support"),
    (
        ("gcc", "uae", "dubai", "saudi", "ksa", "qatar", "middle east", "mena"),
        12,
        "explicit GCC/MENA market focus",
    ),
    (
        ("restaurant", "hospitality", "hotel", "cafe", "food"),
        10,
        "hospitality/F&B vertical — strong GCC demand and SME density",
    ),
    (
        ("property", "real estate", "facility", "field service"),
        8,
        "property/field-service vertical maps to GCC demand",
    ),
    (
        ("recruit", "hiring", "hr ", "payroll"),
        8,
        "recruiting/HR vertical — active GCC market",
    ),
    (("invoice", "invoicing", "billing"), 6, "local invoicing relevance"),
    (("event", "wedding", "booking"), 6, "events/booking vertical relevant to GCC"),
    (
        ("agency", "white label", "white-label", "reseller"),
        8,
        "agency/reseller packaging potential",
    ),
    (
        ("sme", "small business", "small retailers", "shop owners"),
        6,
        "SME focus fits regional distribution",
    ),
]

REGULATED_KEYWORDS = (
    "lending", "loan", "payment processing", "banking", "insurance",
    "medical", "diagnosis", "pharma", "gambling", "betting", "crypto exchange",
)  # fmt: skip

GCC_COUNTRIES = {"AE", "SA", "QA", "KW", "BH", "OM"}


def score_mena(ctx: ScreeningContext, weight: float) -> DimensionScore:
    raw = 35.0  # neutral baseline: remotely operable software with no regional edge
    notes: list[str] = []
    blob = ctx.text_blob()

    concrete_hit = False
    for keywords, points, reason in CONCRETE_SIGNALS:
        if any(k in blob for k in keywords):
            raw += points
            concrete_hit = True
            notes.append(f"+{points:g}: {reason}")

    if ctx.country in GCC_COUNTRIES:
        raw += 10
        concrete_hit = True
        notes.append("+10: already operating in a GCC market")

    audience = (ctx.target_audience or "").lower()
    if audience == "b2b":
        raw += 5
        notes.append("+5: B2B — GCC B2B willingness to pay is stronger than B2C")
    elif audience == "b2c":
        raw -= 5
        notes.append("−5: consumer products face regional payment/price friction")

    if any(k in blob for k in REGULATED_KEYWORDS):
        raw -= 20
        notes.append("−20: likely licensing/regulatory exposure in GCC markets")

    provider = (ctx.payment_provider or "").lower()
    if provider == "stripe":
        notes.append(
            "note: Stripe does not support Lebanese entities — requires a US/UK/UAE "
            "company and bank account; transfer feasibility must be verified"
        )
    elif provider in {"paddle", "lemonsqueezy", "polar"}:
        raw += 5
        notes.append(
            "+5: merchant-of-record provider reduces entity/banking friction for a "
            "Lebanon-based operator"
        )

    if not concrete_hit:
        raw = min(raw, 50.0)
        notes.append(
            "capped at 50: no concrete regional value proposition found — "
            "'could be translated to Arabic' does not count (spec §10)"
        )

    return DimensionScore(
        key="mena_suitability",
        weight=weight,
        raw_score=round(clamp(raw), 2),
        formula="base 35 + concrete regional signals − regulatory exposure; "
        "capped at 50 without a concrete regional value proposition",
        inputs={"country": ctx.country, "payment_provider": ctx.payment_provider},
        notes=notes,
    )
