"""Rule-based red-flag engine (spec §9).

Each rule is a pure function over the :class:`ScreeningContext`; it returns a
:class:`Flag` (with evidence) or ``None``. Rules only fire on evidence that is
actually present — absence of data produces *data-quality* flags, not invented
problems. Critical flags can downgrade a recommendation (see recommend.py).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any
from urllib.parse import urlparse

from app.analysis.context import ScreeningContext
from app.analysis.scoring.dimensions import (
    AI_UPSTREAMS,
    PLATFORM_HOSTED,
    SCRAPING_KEYWORDS,
    WRAPPER_KEYWORDS,
)
from app.enums import RedFlagCategory, Severity


@dataclass(frozen=True)
class Flag:
    rule_id: str
    category: RedFlagCategory
    severity: Severity
    message: str
    evidence: dict[str, Any] = field(default_factory=dict)


Rule = Callable[[ScreeningContext], Flag | None]
_RULES: list[Rule] = []


def rule(fn: Rule) -> Rule:
    _RULES.append(fn)
    return fn


def evaluate_red_flags(ctx: ScreeningContext) -> list[Flag]:
    flags = [f for f in (r(ctx) for r in _RULES) if f is not None]
    order = {
        Severity.CRITICAL: 0, Severity.HIGH: 1, Severity.MEDIUM: 2,
        Severity.LOW: 3, Severity.INFO: 4,
    }  # fmt: skip
    return sorted(flags, key=lambda f: order[f.severity])


# --- financial ------------------------------------------------------------------


@rule
def f01_mrr_high_vs_lifetime(ctx: ScreeningContext) -> Flag | None:
    rm = ctx.metrics.value("revenue_maturity_ratio")
    if rm is not None and rm < 3 and (ctx.snap.mrr_cents or 0) > 0:
        return Flag(
            "F01_mrr_vs_lifetime",
            RedFlagCategory.FINANCIAL,
            Severity.CRITICAL if rm < 2 else Severity.HIGH,
            f"Lifetime revenue is only {rm:.1f} months of current revenue — current "
            "MRR is unproven and may not have survived a single renewal cycle.",
            {"revenue_maturity_ratio": rm},
        )
    return None


@rule
def f02_few_renewal_cycles(ctx: ScreeningContext) -> Flag | None:
    age = ctx.metrics.value("business_age_months")
    if age is not None and age < 4:
        return Flag(
            "F02_few_renewal_cycles",
            RedFlagCategory.FINANCIAL,
            Severity.HIGH,
            f"Business is ~{age:.0f} months old — fewer than three monthly renewal "
            "cycles of evidence.",
            {"age_months": age},
        )
    return None


@rule
def f03_sharp_price_change(ctx: ScreeningContext) -> Flag | None:
    result = ctx.metrics.get("price_change_history")
    if result is None or not result.available:
        return None
    changes = result.inputs.get("changes", [])
    sharp = [c for c in changes if abs(c.get("change_pct", 0)) >= 20]
    if sharp:
        return Flag(
            "F03_sharp_price_change",
            RedFlagCategory.FINANCIAL,
            Severity.MEDIUM,
            f"Asking price changed sharply {len(sharp)} time(s) (≥20%) — ask the "
            "seller why.",
            {"changes": sharp},
        )
    return None


@rule
def f04_growth_from_small_base(ctx: ScreeningContext) -> Flag | None:
    growth = ctx.snap.growth_mrr_30d or ctx.snap.growth_30d
    mrr_usd = (ctx.snap.mrr_cents or 0) / 100
    if growth is not None and growth > 0.5 and 0 < mrr_usd < 1000:
        return Flag(
            "F04_growth_small_base",
            RedFlagCategory.FINANCIAL,
            Severity.MEDIUM,
            f"{growth:.0%} growth on only ${mrr_usd:,.0f} MRR — percentage growth from "
            "a small base is weak evidence.",
            {"growth": growth, "mrr_usd": mrr_usd},
        )
    return None


@rule
def f05_mrr_revenue_mismatch(ctx: ScreeningContext) -> Flag | None:
    share = ctx.metrics.value("mrr_share_of_recent_revenue")
    if share is None:
        return None
    if share < 0.2 or share > 3:
        sev = Severity.HIGH
    elif share < 0.5 or share > 1.5:
        sev = Severity.MEDIUM
    else:
        return None
    direction = "far below" if share < 1 else "far above"
    return Flag(
        "F05_mrr_r30_mismatch",
        RedFlagCategory.FINANCIAL,
        sev,
        f"MRR is {direction} last-30-day revenue (ratio {share:.2f}) — revenue may "
        "include one-time sales, annual prepayments, or stale MRR reporting.",
        {"mrr_share_of_recent_revenue": share},
    )


@rule
def f06_missing_or_implausible_margin(ctx: ScreeningContext) -> Flag | None:
    margin = ctx.snap.profit_margin_last_30d
    if margin is None:
        return Flag(
            "F06_missing_margin",
            RedFlagCategory.DATA_QUALITY,
            Severity.LOW,
            "Profit margin not reported — profitability cannot be assessed from the "
            "listing.",
            {},
        )
    if margin > 95:
        return Flag(
            "F06_implausible_margin",
            RedFlagCategory.FINANCIAL,
            Severity.MEDIUM,
            f"Reported profit margin of {margin:.0f}% is implausibly high once hosting, "
            "tooling, and payment fees are counted.",
            {"profit_margin_pct": margin},
        )
    return None


@rule
def f07_concentrated_subscriptions(ctx: ScreeningContext) -> Flag | None:
    subs = ctx.snap.active_subscriptions
    mrr_usd = (ctx.snap.mrr_cents or 0) / 100
    if subs is not None and subs < 10 and mrr_usd > 2000:
        return Flag(
            "F07_concentrated_subs",
            RedFlagCategory.FINANCIAL,
            Severity.HIGH,
            f"Only {subs} active subscriptions support ${mrr_usd:,.0f} MRR — losing one "
            "customer materially changes the business.",
            {"active_subscriptions": subs, "mrr_usd": mrr_usd},
        )
    return None


@rule
def f08_annual_prepay_dependence(ctx: ScreeningContext) -> Flag | None:
    share = ctx.metrics.value("mrr_share_of_recent_revenue")
    subs = ctx.snap.active_subscriptions or 0
    blob = ctx.text_blob()
    if share is not None and share < 0.3 and (subs > 50 or "annual" in blob):
        return Flag(
            "F08_annual_prepay",
            RedFlagCategory.FINANCIAL,
            Severity.MEDIUM,
            "Recent revenue is dominated by non-MRR amounts alongside many "
            "subscriptions — likely annual prepayments that may not recur monthly.",
            {"mrr_share": share, "active_subscriptions": subs},
        )
    return None


@rule
def f09_revenue_volatility(ctx: ScreeningContext) -> Flag | None:
    vol = ctx.metrics.value("revenue_volatility")
    if vol is not None and vol > 0.4:
        return Flag(
            "F09_high_volatility",
            RedFlagCategory.FINANCIAL,
            Severity.MEDIUM,
            f"30-day revenue varies heavily across snapshots (CV {vol:.2f}).",
            {"revenue_volatility": vol},
        )
    return None


# --- technical ---------------------------------------------------------------------


@rule
def t01_prohibited_scraping(ctx: ScreeningContext) -> Flag | None:
    blob = ctx.text_blob()
    hits = [k for k in SCRAPING_KEYWORDS if k in blob]
    if hits:
        return Flag(
            "T01_scraping_dependency",
            RedFlagCategory.TECHNICAL,
            Severity.CRITICAL,
            "Product appears to depend on scraping / bypassing platform controls "
            f"(matched: {', '.join(hits)}). Platforms prohibit this; the asset can be "
            "shut down unilaterally and may create legal exposure.",
            {"matched_keywords": hits},
        )
    return None


@rule
def t02_single_ai_upstream(ctx: ScreeningContext) -> Flag | None:
    deps = ctx.tech_slugs & AI_UPSTREAMS
    if not deps:
        return None
    blob = ctx.text_blob()
    wrapper = any(k in blob for k in WRAPPER_KEYWORDS)
    return Flag(
        "T02_single_ai_upstream",
        RedFlagCategory.TECHNICAL,
        Severity.HIGH if wrapper else Severity.MEDIUM,
        f"Core functionality depends on external AI provider(s): {', '.join(sorted(deps))}."
        + (" Product reads as a thin wrapper." if wrapper else ""),
        {"ai_dependencies": sorted(deps), "wrapper_language": wrapper},
    )


@rule
def t03_platform_hosted_logic(ctx: ScreeningContext) -> Flag | None:
    deps = ctx.tech_slugs & PLATFORM_HOSTED
    if deps:
        return Flag(
            "T03_platform_hosted",
            RedFlagCategory.TECHNICAL,
            Severity.HIGH,
            f"Critical business logic lives on a third-party platform "
            f"({', '.join(sorted(deps))}) the buyer would not own.",
            {"platforms": sorted(deps)},
        )
    return None


@rule
def t04_provider_transfer_risk(ctx: ScreeningContext) -> Flag | None:
    provider = (ctx.payment_provider or "").lower()
    if provider == "revenuecat":
        return Flag(
            "T04_provider_transfer",
            RedFlagCategory.TECHNICAL,
            Severity.MEDIUM,
            "RevenueCat implies app-store subscriptions; Apple/Google developer-account "
            "transfers are slow and may reset subscriber trust.",
            {"payment_provider": provider},
        )
    if not provider:
        return Flag(
            "T04_provider_unknown",
            RedFlagCategory.DATA_QUALITY,
            Severity.LOW,
            "Payment provider unknown — transferability cannot be assessed.",
            {},
        )
    return None


# --- legal & operational -----------------------------------------------------------


def _domain_core(website: str | None) -> str | None:
    if not website:
        return None
    host = urlparse(website).netloc.lower().removeprefix("www.")
    core = host.split(".")[0] if host else None
    if core:
        for prefix in ("get", "try", "use", "join"):
            if core.startswith(prefix) and len(core) > len(prefix) + 2:
                core = core.removeprefix(prefix)
                break
    return core


@rule
def l01_brand_inconsistency(ctx: ScreeningContext) -> Flag | None:
    core = _domain_core(ctx.website)
    if not core:
        return None
    slug_norm = ctx.slug.replace("-", "")
    similarity = SequenceMatcher(None, core, slug_norm).ratio()
    if similarity < 0.5:
        return Flag(
            "L01_brand_inconsistency",
            RedFlagCategory.LEGAL_OPERATIONAL,
            Severity.MEDIUM,
            f"Listing name/slug ({ctx.slug!r}) does not match the website domain "
            f"({core!r}) — verify the seller actually owns the domain and brand, and "
            "check for an undisclosed rebrand.",
            {"domain_core": core, "slug": ctx.slug, "similarity": round(similarity, 2)},
        )
    return None


@rule
def l02_founder_brand_dependency(ctx: ScreeningContext) -> Flag | None:
    followers = ctx.x_follower_count or 0
    social_channels = {"x-twitter", "tiktok", "instagram", "youtube", "linkedin"}
    # Referrals/word-of-mouth are not independent, transferable distribution.
    non_transferable = social_channels | {"word-of-mouth", "referrals"}
    social_heavy = bool(ctx.channel_slugs & social_channels) and not (
        ctx.channel_slugs - non_transferable
    )
    if followers > 10000 and (social_heavy or not ctx.channel_slugs):
        return Flag(
            "L02_founder_brand_dependency",
            RedFlagCategory.LEGAL_OPERATIONAL,
            Severity.HIGH,
            f"Seller has {followers:,} followers and distribution is social-led — "
            "revenue may not transfer with the asset.",
            {"x_follower_count": followers, "channels": sorted(ctx.channel_slugs)},
        )
    return None


@rule
def l03_regulated_category(ctx: ScreeningContext) -> Flag | None:
    category = (ctx.category or "").lower()
    regulated = {"fintech", "health", "medical", "insurance", "legal", "gambling", "crypto"}
    if category in regulated:
        return Flag(
            "L03_regulated_category",
            RedFlagCategory.LEGAL_OPERATIONAL,
            Severity.HIGH,
            f"Category {category!r} typically requires licences or creates liability "
            "exposure in target markets (including GCC).",
            {"category": category},
        )
    return None


@rule
def l04_sensitive_data(ctx: ScreeningContext) -> Flag | None:
    blob = ctx.text_blob()
    sensitive = ("password", "health record", "medical record", "payroll", "kyc", "identity")
    hits = [k for k in sensitive if k in blob]
    if hits:
        return Flag(
            "L04_sensitive_data",
            RedFlagCategory.LEGAL_OPERATIONAL,
            Severity.MEDIUM,
            f"Product handles sensitive data ({', '.join(hits)}) — customer-data "
            "transfer may require consent and raises breach liability.",
            {"matched": hits},
        )
    return None


@rule
def l05_country_unknown(ctx: ScreeningContext) -> Flag | None:
    if not ctx.country:
        return Flag(
            "L05_country_unknown",
            RedFlagCategory.DATA_QUALITY,
            Severity.LOW,
            "Seller country unknown — legal entity, tax, and sanctions checks needed "
            "before any offer.",
            {},
        )
    return None


# --- market -------------------------------------------------------------------------


@rule
def m01_ai_novelty(ctx: ScreeningContext) -> Flag | None:
    if (ctx.category or "").lower() != "ai":
        return None
    age = ctx.metrics.value("business_age_months")
    growth = ctx.snap.growth_mrr_30d or ctx.snap.growth_30d or 0
    if age is not None and age < 12:
        return Flag(
            "M01_ai_novelty",
            RedFlagCategory.MARKET,
            Severity.HIGH if growth > 1 else Severity.MEDIUM,
            "Young AI product — revenue may reflect novelty traffic that decays, and "
            "the use case may be absorbed by general-purpose assistants.",
            {"age_months": age, "growth": growth},
        )
    return None


@rule
def m02_paid_only_acquisition(ctx: ScreeningContext) -> Flag | None:
    cats = ctx.channel_categories - {""}
    if cats and cats <= {"paid"}:
        return Flag(
            "M02_paid_only_acquisition",
            RedFlagCategory.MARKET,
            Severity.HIGH,
            "All listed acquisition channels are paid — margin depends entirely on ad "
            "economics the buyer must re-learn.",
            {"channels": sorted(ctx.channel_slugs)},
        )
    return None


@rule
def m03_no_distribution_channel(ctx: ScreeningContext) -> Flag | None:
    if not ctx.details_synced:
        return None
    visitors = ctx.snap.visitors_last_30d
    if not ctx.marketing_channels and (visitors is None or visitors < 500):
        return Flag(
            "M03_no_repeatable_channel",
            RedFlagCategory.MARKET,
            Severity.MEDIUM,
            "No identifiable repeatable distribution channel and negligible traffic.",
            {"visitors_last_30d": visitors},
        )
    return None


@rule
def m04_overpriced_for_market(ctx: ScreeningContext) -> Flag | None:
    multiple = ctx.metrics.value("price_to_annual_revenue")
    growth = ctx.snap.growth_mrr_30d or ctx.snap.growth_30d
    if multiple is not None and multiple > 6 and (growth is None or growth <= 0.05):
        return Flag(
            "M04_overpriced",
            RedFlagCategory.MARKET,
            Severity.HIGH,
            f"Asking {multiple:.1f}× annualized revenue without growth to justify it.",
            {"price_to_annual_revenue": multiple, "growth": growth},
        )
    return None


# --- data quality (from validation warnings) ------------------------------------------


@rule
def d01_validation_warnings(ctx: ScreeningContext) -> Flag | None:
    conflicts = [w for w in ctx.validation_warnings if w.get("code") == "revenue_conflict"]
    if conflicts:
        return Flag(
            "D01_revenue_conflict",
            RedFlagCategory.DATA_QUALITY,
            Severity.MEDIUM,
            "; ".join(w["message"] for w in conflicts),
            {"warnings": conflicts},
        )
    return None


@rule
def d02_snapshot_regression(ctx: ScreeningContext) -> Flag | None:
    regressions = [w for w in ctx.validation_warnings if w.get("code") == "snapshot_regression"]
    if regressions:
        return Flag(
            "D02_snapshot_regression",
            RedFlagCategory.DATA_QUALITY,
            Severity.MEDIUM,
            "; ".join(w["message"] for w in regressions),
            {"warnings": regressions},
        )
    return None
