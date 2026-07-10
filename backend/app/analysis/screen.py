"""Screening orchestrator: metrics → dimensions → flags → confidence → verdict.

Creates one ScoringRun per invocation; Score and RedFlag rows reference the run
so historical screenings remain auditable. Calculated metrics are cached on the
snapshot's ``calculated_metrics`` JSON (source financial values are never
touched).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.analysis.confidence import compute_confidence
from app.analysis.context import ScreeningContext
from app.analysis.mena import score_mena
from app.analysis.metrics import SnapshotInputs, compute_metrics
from app.analysis.operator_fit import score_operator_fit
from app.analysis.recommend import decide
from app.analysis.red_flags import evaluate_red_flags
from app.analysis.scoring.dimensions import (
    score_business_maturity,
    score_customer_diversification,
    score_growth_quality,
    score_operational_simplicity,
    score_profitability,
    score_revenue_quality,
    score_revenue_scale,
    score_technical_provider_risk,
    score_valuation_attractiveness,
)
from app.analysis.scoring.engine import DimensionScore, combine
from app.db.base import utcnow
from app.db.models import FinancialSnapshot, RedFlag, Score, ScoringRun, Startup
from app.enums import RunStatus, SaleStatus
from app.logging_setup import get_logger
from app.scoring_config import ScoringConfig

log = get_logger(__name__)

_BASE_SCORERS = {
    "revenue_quality": score_revenue_quality,
    "revenue_scale": score_revenue_scale,
    "growth_quality": score_growth_quality,
    "profitability": score_profitability,
    "valuation_attractiveness": score_valuation_attractiveness,
    "customer_diversification": score_customer_diversification,
    "business_maturity": score_business_maturity,
    "operational_simplicity": score_operational_simplicity,
    "technical_provider_risk": score_technical_provider_risk,
    "mena_suitability": score_mena,
    "operator_fit": score_operator_fit,
}


@dataclass
class ScreenReport:
    run_id: int
    scored: int = 0
    skipped_no_snapshot: int = 0


def build_context(startup: Startup, snapshots: list[FinancialSnapshot]) -> ScreeningContext:
    """Assemble the screening context from the startup row and its history."""
    latest = snapshots[-1]
    history = [
        {
            "mrr_cents": s.mrr_cents,
            "revenue_last_30d_cents": s.revenue_last_30d_cents,
            "asking_price_cents": s.asking_price_cents,
        }
        for s in snapshots
    ]
    span_days = 0.0
    if len(snapshots) > 1:
        span_days = (
            snapshots[-1].captured_at.replace(tzinfo=UTC)
            - snapshots[0].captured_at.replace(tzinfo=UTC)
        ).total_seconds() / 86400
    snap = SnapshotInputs(
        mrr_cents=latest.mrr_cents,
        revenue_last_30d_cents=latest.revenue_last_30d_cents,
        revenue_total_cents=latest.revenue_total_cents,
        asking_price_cents=latest.asking_price_cents,
        profit_margin_last_30d=latest.profit_margin_last_30d,
        growth_30d=latest.growth_30d,
        growth_mrr_30d=latest.growth_mrr_30d,
        active_subscriptions=latest.active_subscriptions,
        customers=latest.customers,
        visitors_last_30d=latest.visitors_last_30d,
        founded_date=startup.founded_date,
    )
    metrics = compute_metrics(snap, history)
    return ScreeningContext(
        slug=startup.slug,
        name=startup.name,
        snap=snap,
        metrics=metrics,
        description=startup.description,
        website=startup.website,
        country=startup.country,
        category=startup.category,
        target_audience=startup.target_audience,
        payment_provider=startup.payment_provider,
        is_merchant_of_record=startup.is_merchant_of_record,
        x_follower_count=startup.x_follower_count,
        founder_message=startup.founder_message,
        tech_stack=startup.tech_stack or [],
        marketing_channels=startup.marketing_channels or [],
        startup_insights=startup.startup_insights or {},
        history=history,
        snapshot_count=len(snapshots),
        snapshot_span_days=span_days,
        validation_warnings=list(latest.validation_warnings or []),
        details_synced=startup.details_synced_at is not None,
    )


class ScreeningService:
    def __init__(self, session: Session, config: ScoringConfig) -> None:
        self._session = session
        self._config = config

    def run(self, only_for_sale: bool = True) -> ScreenReport:
        cfg = self._config
        scoring_run = ScoringRun(
            model_version=cfg.model_version,
            weights=cfg.weights,
            config_snapshot=cfg.raw,
            status=RunStatus.RUNNING,
        )
        self._session.add(scoring_run)
        self._session.flush()
        report = ScreenReport(run_id=scoring_run.id)

        query = select(Startup).options(selectinload(Startup.snapshots))
        if only_for_sale:
            query = query.where(Startup.sale_status == SaleStatus.FOR_SALE)
        startups = list(self._session.scalars(query))

        from app.research.pipeline import independent_source_counts

        source_counts = independent_source_counts(self._session)

        scored: list[Score] = []
        for startup in startups:
            snapshots = sorted(startup.snapshots, key=lambda s: (s.captured_at, s.id))
            if not snapshots:
                report.skipped_no_snapshot += 1
                continue
            ctx = build_context(startup, snapshots)
            ctx.independent_source_count = source_counts.get(startup.id, 0)
            latest = snapshots[-1]
            # Cache derived metrics (audit copy); source values stay untouched.
            latest.calculated_metrics = {
                "model_version": cfg.model_version,
                "metrics": ctx.metrics.as_json(),
            }

            dimensions: dict[str, DimensionScore] = {
                key: scorer(ctx, cfg.weights[key]) for key, scorer in _BASE_SCORERS.items()
            }
            overall = combine(
                dimensions,
                penalty_per_missing=cfg.missing_penalty_per_dimension,
                penalty_cap=cfg.missing_penalty_cap,
            )
            flags = evaluate_red_flags(ctx)
            confidence = compute_confidence(
                ctx, dict(latest.field_status or {}), cfg.confidence_weights
            )
            price_usd = (
                latest.asking_price_cents / 100
                if latest.asking_price_cents is not None
                else None
            )
            tier = cfg.tier_for_price(price_usd)
            verdict = decide(
                overall.overall,
                confidence.score,
                flags,
                price_present=price_usd is not None,
                revenue_multiple=ctx.metrics.value("price_to_annual_revenue"),
                thresholds=cfg.recommendation,
            )

            score = Score(
                startup_id=startup.id,
                snapshot_id=latest.id,
                scoring_run_id=scoring_run.id,
                model_version=cfg.model_version,
                dimension_scores={k: d.as_json() for k, d in overall.dimensions.items()},
                penalties={
                    "missing_data_penalty": overall.missing_data_penalty,
                    "missing_dimensions": overall.missing_dimensions,
                    "weight_coverage": overall.weight_coverage,
                },
                overall_score=overall.overall,
                confidence_score=confidence.score,
                confidence_level=confidence.level,
                confidence_components=confidence.components,
                mena_score=dimensions["mena_suitability"].raw_score,
                operator_fit_score=dimensions["operator_fit"].raw_score,
                recommendation=verdict.recommendation,
                recommendation_reasons=verdict.reasons,
                change_conditions=verdict.change_conditions,
                budget_tier=tier.key if tier else None,
            )
            self._session.add(score)
            for flag in flags:
                self._session.add(
                    RedFlag(
                        startup_id=startup.id,
                        snapshot_id=latest.id,
                        scoring_run_id=scoring_run.id,
                        rule_id=flag.rule_id,
                        category=flag.category,
                        severity=flag.severity,
                        message=flag.message,
                        evidence=flag.evidence,
                    )
                )
            scored.append(score)
            report.scored += 1

        # Ranks: overall + within each budget tier.
        scored.sort(key=lambda s: s.overall_score, reverse=True)
        for i, score in enumerate(scored, start=1):
            score.overall_rank = i
        for tier_cfg in cfg.budget_tiers:
            tier_scores = [s for s in scored if s.budget_tier == tier_cfg.key]
            for i, score in enumerate(tier_scores, start=1):
                score.tier_rank = i

        scoring_run.startups_scored = report.scored
        scoring_run.status = RunStatus.COMPLETED
        scoring_run.finished_at = utcnow()
        self._session.flush()
        log.info("screening_complete", run_id=scoring_run.id, scored=report.scored)
        return report


def latest_scores(session: Session) -> list[tuple[Startup, Score]]:
    """(startup, score) pairs from the most recent completed scoring run."""
    last_run_id = session.scalar(
        select(ScoringRun.id)
        .where(ScoringRun.status == RunStatus.COMPLETED)
        .order_by(ScoringRun.id.desc())
        .limit(1)
    )
    if last_run_id is None:
        return []
    rows = session.execute(
        select(Startup, Score)
        .join(Score, Score.startup_id == Startup.id)
        .where(Score.scoring_run_id == last_run_id)
        .order_by(Score.overall_score.desc())
    )
    return [(startup, score) for startup, score in rows]


def latest_flags(session: Session, run_id: int | None = None) -> dict[int, list[RedFlag]]:
    """Red flags grouped by startup for a scoring run (default: latest)."""
    if run_id is None:
        run_id = session.scalar(
            select(ScoringRun.id)
            .where(ScoringRun.status == RunStatus.COMPLETED)
            .order_by(ScoringRun.id.desc())
            .limit(1)
        )
    if run_id is None:
        return {}
    result: dict[int, list[RedFlag]] = {}
    for flag in session.scalars(select(RedFlag).where(RedFlag.scoring_run_id == run_id)):
        result.setdefault(flag.startup_id, []).append(flag)
    return result
