"""API routes for the dashboard (spec §20)."""

from __future__ import annotations

from statistics import median
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.analysis.rankings import build_rankings
from app.analysis.screen import latest_flags, latest_scores
from app.api.deps import get_db
from app.api.serializers import (
    flag_json,
    score_json,
    snapshot_json,
    source_json,
    startup_row_json,
    usd,
)
from app.config import get_settings
from app.db.models import (
    AppSetting,
    InvestmentMemo,
    LlmRun,
    RedFlag,
    ResearchSource,
    ResearchTask,
    Score,
    ScoringRun,
    Startup,
    SyncRun,
)
from app.enums import SaleStatus, Severity
from app.scoring_config import ScoringConfig, ScoringConfigError, load_scoring_config
from app.trustmrr.timeline import compute_timeline

router = APIRouter()

DbDep = Annotated[Session, Depends(get_db)]

SETTINGS_OVERRIDE_KEY = "scoring_overrides"


def _overrides(db: Session) -> dict[str, Any]:
    row = db.get(AppSetting, SETTINGS_OVERRIDE_KEY)
    return dict(row.value) if row and isinstance(row.value, dict) else {}


def _config(db: Session) -> ScoringConfig:
    return load_scoring_config(overrides=_overrides(db))


def _latest_pairs(db: Session) -> list[tuple[Startup, Score]]:
    return latest_scores(db)


def _flag_counts(db: Session) -> dict[int, tuple[int, int]]:
    counts: dict[int, tuple[int, int]] = {}
    for startup_id, flags in latest_flags(db).items():
        crit = sum(1 for f in flags if f.severity == Severity.CRITICAL)
        high = sum(1 for f in flags if f.severity == Severity.HIGH)
        counts[startup_id] = (crit, high)
    return counts


# ------------------------------------------------------------------- overview


@router.get("/overview")
def overview(db: DbDep) -> dict[str, Any]:
    total = db.scalar(select(func.count(Startup.id))) or 0
    for_sale = (
        db.scalar(
            select(func.count(Startup.id)).where(Startup.sale_status == SaleStatus.FOR_SALE)
        )
        or 0
    )
    pairs = _latest_pairs(db)
    prices = [
        s.asking_price_cents / 100
        for s, _ in pairs
        if s.asking_price_cents is not None
    ]
    multiples = []
    for _startup, score in pairs:
        dim = score.dimension_scores.get("valuation_attractiveness", {})
        multiple = dim.get("inputs", {}).get("price_to_annual_revenue")
        if multiple is not None:
            multiples.append(multiple)
    last_sync = db.scalar(select(SyncRun).order_by(SyncRun.id.desc()).limit(1))
    last_screen = db.scalar(select(ScoringRun).order_by(ScoringRun.id.desc()).limit(1))
    research_counts: dict[str, int] = {
        status: count
        for status, count in db.execute(
            select(ResearchTask.status, func.count()).group_by(ResearchTask.status)
        )
    }
    score_histogram = [0] * 10
    tier_distribution: dict[str, int] = {}
    reco_distribution: dict[str, int] = {}
    for _, score in pairs:
        bucket = min(int(score.overall_score // 10), 9)
        score_histogram[bucket] += 1
        if score.budget_tier:
            tier_distribution[score.budget_tier] = tier_distribution.get(score.budget_tier, 0) + 1
        reco_distribution[score.recommendation] = (
            reco_distribution.get(score.recommendation, 0) + 1
        )
    return {
        "startups_synced": total,
        "startups_for_sale": for_sale,
        "scored": len(pairs),
        "total_asking_usd": round(sum(prices), 2) if prices else 0,
        "median_revenue_multiple": round(median(multiples), 2) if multiples else None,
        "score_histogram": score_histogram,
        "tier_distribution": tier_distribution,
        "recommendation_distribution": reco_distribution,
        "last_sync": {
            "at": last_sync.started_at.isoformat(),
            "mode": last_sync.mode,
            "status": last_sync.status,
            "startups_seen": last_sync.startups_seen,
        }
        if last_sync
        else None,
        "last_screen": {
            "at": last_screen.started_at.isoformat(),
            "model_version": last_screen.model_version,
            "startups_scored": last_screen.startups_scored,
        }
        if last_screen
        else None,
        "research": research_counts,
    }


# ------------------------------------------------------------------- startups


@router.get("/startups")
def list_startups(
    db: DbDep,
    recommendation: str | None = None,
    tier: str | None = None,
    category: str | None = None,
    country: str | None = None,
    min_score: float | None = Query(default=None, ge=0, le=100),
    min_mena: float | None = Query(default=None, ge=0, le=100),
    min_fit: float | None = Query(default=None, ge=0, le=100),
    min_confidence: float | None = Query(default=None, ge=0, le=100),
    min_mrr_usd: float | None = None,
    max_price_usd: float | None = None,
    max_multiple: float | None = None,
    min_margin: float | None = None,
    min_age_months: float | None = None,
    min_subscriptions: int | None = None,
    exclude_critical: bool = False,
    sale_status: str | None = None,
) -> list[dict[str, Any]]:
    pairs = _latest_pairs(db)
    counts = _flag_counts(db)
    snapshots = {
        s.id: sorted(s.snapshots, key=lambda x: (x.captured_at, x.id))[-1]
        for s, _ in pairs
        if s.snapshots
    }
    rows = []
    for startup, score in pairs:
        snap = snapshots.get(startup.id)
        crit, high = counts.get(startup.id, (0, 0))
        row = startup_row_json(startup, score, snap, crit, high)
        if recommendation and row["recommendation"] != recommendation:
            continue
        if tier and row["budget_tier"] != tier:
            continue
        if category and (row["category"] or "").lower() != category.lower():
            continue
        if country and (row["country"] or "").upper() != country.upper():
            continue
        if sale_status and row["sale_status"] != sale_status:
            continue
        if min_score is not None and (row["overall_score"] or 0) < min_score:
            continue
        if min_mena is not None and (row["mena_score"] or 0) < min_mena:
            continue
        if min_fit is not None and (row["operator_fit_score"] or 0) < min_fit:
            continue
        if min_confidence is not None and (row["confidence_score"] or 0) < min_confidence:
            continue
        if min_mrr_usd is not None and (row["mrr_usd"] or 0) < min_mrr_usd:
            continue
        if max_price_usd is not None and (
            row["asking_price_usd"] is None or row["asking_price_usd"] > max_price_usd
        ):
            continue
        if max_multiple is not None and (
            row["revenue_multiple"] is None or row["revenue_multiple"] > max_multiple
        ):
            continue
        if min_margin is not None and (row["profit_margin"] or -1) < min_margin:
            continue
        if min_age_months is not None and (row["business_age_months"] or 0) < min_age_months:
            continue
        if min_subscriptions is not None and (row["active_subscriptions"] or 0) < min_subscriptions:
            continue
        if exclude_critical and crit > 0:
            continue
        rows.append(row)
    return rows


@router.get("/startups/{slug}")
def startup_detail(slug: str, db: DbDep) -> dict[str, Any]:
    startup = db.scalar(
        select(Startup)
        .where(Startup.slug == slug)
        .options(selectinload(Startup.snapshots))
    )
    if startup is None:
        raise HTTPException(404, f"startup {slug!r} not found")
    snapshots = sorted(startup.snapshots, key=lambda s: (s.captured_at, s.id))
    latest = snapshots[-1] if snapshots else None
    score = db.scalar(
        select(Score)
        .where(Score.startup_id == startup.id)
        .order_by(Score.scoring_run_id.desc())
        .limit(1)
    )
    flags = (
        list(
            db.scalars(
                select(RedFlag).where(
                    RedFlag.startup_id == startup.id,
                    RedFlag.scoring_run_id == score.scoring_run_id,
                )
            )
        )
        if score
        else []
    )
    sources = list(
        db.scalars(
            select(ResearchSource)
            .where(ResearchSource.startup_id == startup.id)
            .order_by(ResearchSource.id)
        )
    )
    memo = db.scalar(
        select(InvestmentMemo)
        .where(InvestmentMemo.startup_id == startup.id)
        .order_by(InvestmentMemo.version.desc())
        .limit(1)
    )
    timeline = [
        {
            "field": e.field,
            "label": e.label,
            "old": e.old,
            "new": e.new,
            "at": e.to_ts.isoformat(),
        }
        for e in compute_timeline(snapshots)
    ]
    return {
        "startup": {
            "slug": startup.slug,
            "name": startup.name,
            "description": startup.description,
            "website": startup.website,
            "listing_url": startup.listing_url,
            "country": startup.country,
            "category": startup.category,
            "target_audience": startup.target_audience,
            "founded_date": startup.founded_date.isoformat() if startup.founded_date else None,
            "payment_provider": startup.payment_provider,
            "is_merchant_of_record": startup.is_merchant_of_record,
            "x_handle": startup.x_handle,
            "x_follower_count": startup.x_follower_count,
            "tech_stack": startup.tech_stack,
            "marketing_channels": startup.marketing_channels,
            "startup_insights": startup.startup_insights,
            "cofounders": startup.cofounders,
            "founder_message": startup.founder_message,
            "sale_status": startup.sale_status,
            "asking_price_usd": usd(startup.asking_price_cents),
            "first_listed_for_sale_at": startup.first_listed_for_sale_at.isoformat()
            if startup.first_listed_for_sale_at
            else None,
            "last_synced_at": startup.last_synced_at.isoformat(),
        },
        "snapshots": [snapshot_json(s) for s in snapshots],
        "calculated_metrics": (latest.calculated_metrics or {}).get("metrics", {})
        if latest
        else {},
        "score": score_json(score, full=True) if score else None,
        "red_flags": [flag_json(f) for f in flags],
        "sources": [source_json(s) for s in sources],
        "timeline": timeline,
        "memo": {
            "version": memo.version,
            "generated_at": memo.generated_at.isoformat(),
            "final_verdict": memo.final_verdict,
            "sections": memo.sections,
            "recommended_valuation": memo.recommended_valuation,
            "deal_structure": memo.deal_structure,
            "diligence_questions": memo.diligence_questions,
        }
        if memo
        else None,
    }


# ------------------------------------------------------------------- rankings


@router.get("/rankings")
def rankings(db: DbDep) -> dict[str, list[dict[str, Any]]]:
    config = _config(db)
    pairs = _latest_pairs(db)
    flags = latest_flags(db)
    severities = {sid: [f.severity for f in fl] for sid, fl in flags.items()}
    families = build_rankings(pairs, severities, [t.key for t in config.budget_tiers])
    return {key: [e.as_json() for e in entries[:15]] for key, entries in families.items()}


# ------------------------------------------------------------------- compare


@router.get("/compare")
def compare(
    db: DbDep, slugs: str = Query(..., description="comma-separated, 2-5 slugs")
) -> list[dict[str, Any]]:
    wanted = [s.strip() for s in slugs.split(",") if s.strip()]
    if not 2 <= len(wanted) <= 5:
        raise HTTPException(400, "compare 2 to 5 slugs")
    result = []
    for slug in wanted:
        result.append(startup_detail(slug, db))
    return result


# ------------------------------------------------------------------- research


@router.get("/research/queue")
def research_queue(db: DbDep) -> dict[str, Any]:
    tasks = list(db.scalars(select(ResearchTask).order_by(ResearchTask.id.desc())))
    startups = {
        s.id: s for s in db.scalars(
            select(Startup).where(Startup.id.in_([t.startup_id for t in tasks]))
        )
    } if tasks else {}
    llm_cost = db.scalar(select(func.coalesce(func.sum(LlmRun.cost_usd), 0.0))) or 0.0
    llm_tokens = db.scalar(
        select(func.coalesce(func.sum(LlmRun.input_tokens + LlmRun.output_tokens), 0))
    ) or 0
    return {
        "tasks": [
            {
                "id": t.id,
                "slug": startups[t.startup_id].slug if t.startup_id in startups else None,
                "name": startups[t.startup_id].name if t.startup_id in startups else None,
                "status": t.status,
                "created_at": t.created_at.isoformat(),
                "completed_at": t.completed_at.isoformat() if t.completed_at else None,
                "sources_fetched": t.sources_fetched,
                "missing_evidence": t.missing_evidence,
                "manual_followups": t.manual_followups,
                "error": t.error,
            }
            for t in tasks
        ],
        "llm_total_cost_usd": round(llm_cost, 4),
        "llm_total_tokens": llm_tokens,
        "note": "Research and LLM runs are triggered from the CLI "
        "(`trustmrr research`, `trustmrr memo`) so that high-cost operations "
        "always require an explicit user action.",
    }


# ------------------------------------------------------------------- settings


class SettingsUpdate(BaseModel):
    weights: dict[str, float] | None = None
    budget_tiers: list[dict[str, Any]] | None = None
    recommendation: dict[str, float] | None = None
    research: dict[str, float] | None = None


@router.get("/settings")
def get_app_settings(db: DbDep) -> dict[str, Any]:
    config = _config(db)
    settings = get_settings()
    return {
        "scoring": {
            "model_version": config.model_version,
            "weights": config.weights,
            "budget_tiers": [
                {"key": t.key, "label": t.label, "min": t.min_usd, "max": t.max_usd}
                for t in config.budget_tiers
            ],
            "recommendation": config.recommendation,
            "research": config.research,
        },
        "overrides": _overrides(db),
        "llm": {
            "model": settings.llm_model,
            "max_companies_per_run": settings.llm_max_companies_per_run,
            "max_tokens_per_company": settings.llm_max_tokens_per_company,
            "max_total_cost_usd": settings.llm_max_total_cost_usd,
            "openai_key_configured": bool(settings.openai_api_key),
            "anthropic_key_configured": bool(settings.anthropic_api_key),
        },
        "search": {
            "tavily_key_configured": bool(settings.tavily_api_key),
            "serpapi_key_configured": bool(settings.serpapi_api_key),
        },
        "trustmrr_key_configured": bool(settings.trustmrr_api_key),
        # Secrets are never returned — only whether they are configured.
    }


@router.put("/settings")
def update_app_settings(update: SettingsUpdate, db: DbDep) -> dict[str, Any]:
    overrides = _overrides(db)
    payload = update.model_dump(exclude_none=True)
    overrides.update(payload)
    try:
        load_scoring_config(overrides=overrides)  # validate before saving
    except ScoringConfigError as exc:
        raise HTTPException(422, str(exc)) from exc
    row = db.get(AppSetting, SETTINGS_OVERRIDE_KEY)
    if row is None:
        row = AppSetting(key=SETTINGS_OVERRIDE_KEY, value=overrides)
        db.add(row)
    else:
        row.value = overrides
    db.flush()
    return {"saved": True, "overrides": overrides}


@router.delete("/settings/overrides")
def clear_overrides(db: DbDep) -> dict[str, Any]:
    row = db.get(AppSetting, SETTINGS_OVERRIDE_KEY)
    if row is not None:
        db.delete(row)
        db.flush()
    return {"saved": True, "overrides": {}}
