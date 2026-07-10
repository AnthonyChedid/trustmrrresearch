"""Normalized data model.

Conventions
-----------
* Money is stored as **integer USD cents** exactly as TrustMRR delivers it;
  derived math converts to ``Decimal`` dollars in the analysis layer.
* Timestamps are timezone-aware UTC.
* ``field_status`` JSON columns record whether each nullable metric is a real
  value, missing, invalid, not applicable, or unverified — a NULL alone never
  means "zero".
* Financial history is append-only: every sync creates a new
  ``FinancialSnapshot``; rows are never mutated afterwards.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, utcnow
from app.enums import (
    Confidence,
    FactType,
    Recommendation,
    RedFlagCategory,
    ResearchTaskStatus,
    RunStatus,
    SaleStatus,
    Severity,
    SourceStatus,
    SourceType,
    SyncMode,
)


class SyncRun(Base):
    __tablename__ = "sync_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mode: Mapped[str] = mapped_column(String(20), default=SyncMode.INCREMENTAL)
    status: Mapped[str] = mapped_column(String(20), default=RunStatus.RUNNING)
    pages_fetched: Mapped[int] = mapped_column(Integer, default=0)
    startups_seen: Mapped[int] = mapped_column(Integer, default=0)
    startups_created: Mapped[int] = mapped_column(Integer, default=0)
    startups_updated: Mapped[int] = mapped_column(Integer, default=0)
    details_fetched: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)

    raw_responses: Mapped[list[RawResponse]] = relationship(back_populates="sync_run")


class RawResponse(Base):
    """Verbatim API response preserved for audit (also mirrored to disk)."""

    __tablename__ = "raw_responses"

    id: Mapped[int] = mapped_column(primary_key=True)
    sync_run_id: Mapped[int | None] = mapped_column(ForeignKey("sync_runs.id"))
    endpoint: Mapped[str] = mapped_column(String(500))
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # never contains auth
    status_code: Mapped[int] = mapped_column(Integer)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    rate_limit_meta: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    body: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSON)
    file_path: Mapped[str | None] = mapped_column(String(1000))
    body_sha256: Mapped[str | None] = mapped_column(String(64))

    sync_run: Mapped[SyncRun | None] = relationship(back_populates="raw_responses")


class Startup(Base):
    __tablename__ = "startups"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    icon_url: Mapped[str | None] = mapped_column(String(1000))
    website: Mapped[str | None] = mapped_column(String(1000))
    country: Mapped[str | None] = mapped_column(String(2))
    category: Mapped[str | None] = mapped_column(String(100), index=True)
    target_audience: Mapped[str | None] = mapped_column(String(50))
    founded_date: Mapped[date | None] = mapped_column(Date)
    x_handle: Mapped[str | None] = mapped_column(String(100))
    x_follower_count: Mapped[int | None] = mapped_column(Integer)
    cofounders: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    payment_provider: Mapped[str | None] = mapped_column(String(100))
    is_merchant_of_record: Mapped[bool | None] = mapped_column(Boolean)
    tech_stack: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    marketing_channels: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    startup_insights: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    domain_rating: Mapped[float | None] = mapped_column(Float)
    trustmrr_rank: Mapped[int | None] = mapped_column(Integer)

    sale_status: Mapped[str] = mapped_column(String(20), default=SaleStatus.UNKNOWN, index=True)
    asking_price_cents: Mapped[int | None] = mapped_column(BigInteger)
    founder_message: Mapped[str | None] = mapped_column(Text)  # seller claim, untrusted
    first_listed_for_sale_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    listing_url: Mapped[str | None] = mapped_column(String(1000))

    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    details_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    snapshots: Mapped[list[FinancialSnapshot]] = relationship(
        back_populates="startup", order_by="FinancialSnapshot.captured_at"
    )
    scores: Mapped[list[Score]] = relationship(back_populates="startup")
    red_flags: Mapped[list[RedFlag]] = relationship(back_populates="startup")
    research_sources: Mapped[list[ResearchSource]] = relationship(back_populates="startup")
    findings: Mapped[list[AnalystFinding]] = relationship(back_populates="startup")
    memos: Mapped[list[InvestmentMemo]] = relationship(back_populates="startup")


class FinancialSnapshot(Base):
    __tablename__ = "financial_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    startup_id: Mapped[int] = mapped_column(ForeignKey("startups.id"), index=True)
    sync_run_id: Mapped[int | None] = mapped_column(ForeignKey("sync_runs.id"))
    raw_response_id: Mapped[int | None] = mapped_column(ForeignKey("raw_responses.id"))
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    source_endpoint: Mapped[str | None] = mapped_column(String(500))
    currency: Mapped[str] = mapped_column(String(3), default="USD")

    mrr_cents: Mapped[int | None] = mapped_column(BigInteger)
    revenue_last_30d_cents: Mapped[int | None] = mapped_column(BigInteger)
    revenue_total_cents: Mapped[int | None] = mapped_column(BigInteger)
    asking_price_cents: Mapped[int | None] = mapped_column(BigInteger)
    profit_margin_last_30d: Mapped[float | None] = mapped_column(Float)  # 0-100
    growth_30d: Mapped[float | None] = mapped_column(Float)
    growth_mrr_30d: Mapped[float | None] = mapped_column(Float)
    multiple: Mapped[float | None] = mapped_column(Float)
    active_subscriptions: Mapped[int | None] = mapped_column(Integer)
    customers: Mapped[int | None] = mapped_column(Integer)
    visitors_last_30d: Mapped[int | None] = mapped_column(Integer)
    search_impressions_last_30d: Mapped[int | None] = mapped_column(Integer)
    revenue_per_visitor: Mapped[float | None] = mapped_column(Float)
    on_sale: Mapped[bool | None] = mapped_column(Boolean)
    trustmrr_rank: Mapped[int | None] = mapped_column(Integer)

    # Refunds/chargebacks are not exposed by the TrustMRR API today; kept for
    # future providers so absence is explicit, not implied.
    refunds_cents: Mapped[int | None] = mapped_column(BigInteger)
    chargebacks_cents: Mapped[int | None] = mapped_column(BigInteger)

    field_status: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    validation_warnings: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    calculated_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    startup: Mapped[Startup] = relationship(back_populates="snapshots")


class ScoringRun(Base):
    __tablename__ = "scoring_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    model_version: Mapped[str] = mapped_column(String(50))
    weights: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    startups_scored: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default=RunStatus.RUNNING)


class Score(Base):
    __tablename__ = "scores"
    __table_args__ = (UniqueConstraint("startup_id", "scoring_run_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    startup_id: Mapped[int] = mapped_column(ForeignKey("startups.id"), index=True)
    snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("financial_snapshots.id"))
    scoring_run_id: Mapped[int] = mapped_column(ForeignKey("scoring_runs.id"), index=True)
    model_version: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    # Full audit trail: {dimension: {inputs, formula, weight, raw_score,
    # weighted_score, missing_data_penalty, confidence_adjustment, notes}}
    dimension_scores: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    penalties: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    overall_score: Mapped[float] = mapped_column(Float)
    confidence_score: Mapped[float] = mapped_column(Float)
    confidence_level: Mapped[str] = mapped_column(String(10), default=Confidence.UNKNOWN)
    confidence_components: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    mena_score: Mapped[float | None] = mapped_column(Float)
    operator_fit_score: Mapped[float | None] = mapped_column(Float)

    recommendation: Mapped[str] = mapped_column(String(20), default=Recommendation.WATCH)
    recommendation_reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    change_conditions: Mapped[list[str]] = mapped_column(JSON, default=list)
    budget_tier: Mapped[str | None] = mapped_column(String(50), index=True)
    tier_rank: Mapped[int | None] = mapped_column(Integer)
    overall_rank: Mapped[int | None] = mapped_column(Integer)

    startup: Mapped[Startup] = relationship(back_populates="scores")


class RedFlag(Base):
    __tablename__ = "red_flags"

    id: Mapped[int] = mapped_column(primary_key=True)
    startup_id: Mapped[int] = mapped_column(ForeignKey("startups.id"), index=True)
    snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("financial_snapshots.id"))
    scoring_run_id: Mapped[int | None] = mapped_column(ForeignKey("scoring_runs.id"), index=True)
    rule_id: Mapped[str] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(30), default=RedFlagCategory.FINANCIAL)
    severity: Mapped[str] = mapped_column(String(20), default=Severity.MEDIUM)
    message: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    startup: Mapped[Startup] = relationship(back_populates="red_flags")


class ResearchTask(Base):
    __tablename__ = "research_tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    startup_id: Mapped[int] = mapped_column(ForeignKey("startups.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default=ResearchTaskStatus.PENDING)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sources_fetched: Mapped[int] = mapped_column(Integer, default=0)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    missing_evidence: Mapped[list[str]] = mapped_column(JSON, default=list)
    manual_followups: Mapped[list[str]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text)


class ResearchSource(Base):
    __tablename__ = "research_sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    startup_id: Mapped[int] = mapped_column(ForeignKey("startups.id"), index=True)
    research_task_id: Mapped[int | None] = mapped_column(ForeignKey("research_tasks.id"))
    url: Mapped[str] = mapped_column(String(2000))
    domain: Mapped[str] = mapped_column(String(500))
    page_title: Mapped[str | None] = mapped_column(String(1000))
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    source_type: Mapped[str] = mapped_column(String(30), default=SourceType.OTHER)
    reliability: Mapped[str] = mapped_column(String(10), default=Confidence.UNKNOWN)
    is_first_party: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(30), default=SourceStatus.FETCHED)
    excerpt: Mapped[str | None] = mapped_column(Text)  # untrusted content, data only
    extracted_claims: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    content_sha256: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)

    startup: Mapped[Startup] = relationship(back_populates="research_sources")


class AnalystFinding(Base):
    __tablename__ = "analyst_findings"

    id: Mapped[int] = mapped_column(primary_key=True)
    startup_id: Mapped[int] = mapped_column(ForeignKey("startups.id"), index=True)
    category: Mapped[str] = mapped_column(String(100))
    text: Mapped[str] = mapped_column(Text)
    evidence_refs: Mapped[list[int]] = mapped_column(JSON, default=list)  # ResearchSource ids
    severity: Mapped[str] = mapped_column(String(20), default=Severity.INFO)
    confidence: Mapped[str] = mapped_column(String(10), default=Confidence.UNKNOWN)
    fact_type: Mapped[str] = mapped_column(String(30), default=FactType.UNKNOWN)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    startup: Mapped[Startup] = relationship(back_populates="findings")


class LlmRun(Base):
    __tablename__ = "llm_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    startup_id: Mapped[int | None] = mapped_column(ForeignKey("startups.id"), index=True)
    purpose: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(100))
    prompt_version: Mapped[str] = mapped_column(String(50))
    input_source_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    output_text: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class InvestmentMemo(Base):
    __tablename__ = "investment_memos"

    id: Mapped[int] = mapped_column(primary_key=True)
    startup_id: Mapped[int] = mapped_column(ForeignKey("startups.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    input_snapshot_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    llm_run_id: Mapped[int | None] = mapped_column(ForeignKey("llm_runs.id"))
    sections: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    final_verdict: Mapped[str] = mapped_column(String(20), default=Recommendation.WATCH)
    recommended_valuation: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    deal_structure: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    diligence_questions: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)

    startup: Mapped[Startup] = relationship(back_populates="memos")


class AppSetting(Base):
    """UI-editable, non-secret configuration overrides (weights, tiers, ...)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
