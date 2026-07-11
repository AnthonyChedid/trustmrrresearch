"""JSON serialization helpers shared by API routers and report generators."""

from __future__ import annotations

from typing import Any

from app.db.models import FinancialSnapshot, RedFlag, ResearchSource, Score, Startup


def usd(cents: int | None) -> float | None:
    return round(cents / 100, 2) if cents is not None else None


def snapshot_json(s: FinancialSnapshot) -> dict[str, Any]:
    return {
        "id": s.id,
        "captured_at": s.captured_at.isoformat(),
        "currency": s.currency,
        "mrr_usd": usd(s.mrr_cents),
        "revenue_last_30d_usd": usd(s.revenue_last_30d_cents),
        "revenue_total_usd": usd(s.revenue_total_cents),
        "asking_price_usd": usd(s.asking_price_cents),
        "profit_margin_last_30d": s.profit_margin_last_30d,
        "growth_30d": s.growth_30d,
        "growth_mrr_30d": s.growth_mrr_30d,
        "active_subscriptions": s.active_subscriptions,
        "customers": s.customers,
        "visitors_last_30d": s.visitors_last_30d,
        "on_sale": s.on_sale,
        "field_status": s.field_status,
        "validation_warnings": s.validation_warnings,
    }


def score_json(s: Score, full: bool = False) -> dict[str, Any]:
    base: dict[str, Any] = {
        "overall_score": s.overall_score,
        "confidence_score": s.confidence_score,
        "confidence_level": s.confidence_level,
        "mena_score": s.mena_score,
        "operator_fit_score": s.operator_fit_score,
        "recommendation": s.recommendation,
        "budget_tier": s.budget_tier,
        "tier_rank": s.tier_rank,
        "overall_rank": s.overall_rank,
        "model_version": s.model_version,
    }
    if full:
        base.update(
            {
                "dimension_scores": s.dimension_scores,
                "penalties": s.penalties,
                "confidence_components": s.confidence_components,
                "recommendation_reasons": s.recommendation_reasons,
                "change_conditions": s.change_conditions,
            }
        )
    return base


def flag_json(f: RedFlag) -> dict[str, Any]:
    return {
        "rule_id": f.rule_id,
        "category": f.category,
        "severity": f.severity,
        "message": f.message,
        "evidence": f.evidence,
    }


def source_json(s: ResearchSource) -> dict[str, Any]:
    return {
        "id": s.id,
        "url": s.url,
        "domain": s.domain,
        "page_title": s.page_title,
        "source_type": s.source_type,
        "reliability": s.reliability,
        "is_first_party": s.is_first_party,
        "status": s.status,
        "retrieved_at": s.retrieved_at.isoformat(),
        "excerpt": s.excerpt,
        "error": s.error,
    }


def startup_row_json(
    startup: Startup, score: Score | None, snapshot: FinancialSnapshot | None,
    critical_flags: int = 0, high_flags: int = 0,
) -> dict[str, Any]:
    metrics = (snapshot.calculated_metrics or {}).get("metrics", {}) if snapshot else {}

    def metric(key: str) -> float | None:
        m = metrics.get(key)
        return m.get("value") if isinstance(m, dict) and m.get("available") else None

    return {
        "slug": startup.slug,
        "name": startup.name,
        "category": startup.category,
        "country": startup.country,
        "website": startup.website,
        "sale_status": startup.sale_status,
        "asking_price_usd": usd(startup.asking_price_cents),
        "payment_provider": startup.payment_provider,
        "mrr_usd": usd(snapshot.mrr_cents) if snapshot else None,
        "revenue_30d_usd": usd(snapshot.revenue_last_30d_cents) if snapshot else None,
        "profit_margin": snapshot.profit_margin_last_30d if snapshot else None,
        "active_subscriptions": snapshot.active_subscriptions if snapshot else None,
        "growth_mrr_30d": snapshot.growth_mrr_30d if snapshot else None,
        "revenue_multiple": metric("price_to_annual_revenue"),
        "business_age_months": metric("business_age_months"),
        "critical_flags": critical_flags,
        "high_flags": high_flags,
        **(score_json(score) if score else {
            "overall_score": None, "confidence_score": None, "confidence_level": None,
            "mena_score": None, "operator_fit_score": None, "recommendation": None,
            "budget_tier": None, "tier_rank": None, "overall_rank": None,
            "model_version": None,
        }),
    }
