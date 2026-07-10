"""Pydantic models of the *verified* TrustMRR API (docs fetched 2026-07-10).

Money fields are integer **USD cents** exactly as delivered. Date fields are
kept as raw strings here; lenient parsing (with validation warnings instead of
crashes) happens in ``app.quality.validation``.

Unknown extra fields are preserved (``extra="allow"``) so raw payloads survive
schema drift; a schema-validation warning is emitted by the sync layer when
unexpected shapes appear.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _ApiModel(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class Revenue(_ApiModel):
    last_30_days: int | None = Field(default=None, alias="last30Days")
    mrr: int | None = None
    total: int | None = None


class StartupListItem(_ApiModel):
    name: str
    slug: str
    icon: str | None = None
    description: str | None = None
    website: str | None = None
    country: str | None = None
    founded_date: str | None = Field(default=None, alias="foundedDate")
    category: str | None = None
    payment_provider: str | None = Field(default=None, alias="paymentProvider")
    target_audience: str | None = Field(default=None, alias="targetAudience")
    revenue: Revenue | None = None
    customers: int | None = None
    active_subscriptions: int | None = Field(default=None, alias="activeSubscriptions")
    asking_price: int | None = Field(default=None, alias="askingPrice")
    profit_margin_last_30_days: float | None = Field(
        default=None, alias="profitMarginLast30Days"
    )
    growth_30d: float | None = Field(default=None, alias="growth30d")
    growth_mrr_30d: float | None = Field(default=None, alias="growthMRR30d")
    multiple: float | None = None
    rank: int | None = None
    visitors_last_30_days: int | None = Field(default=None, alias="visitorsLast30Days")
    google_search_impressions_last_30_days: int | None = Field(
        default=None, alias="googleSearchImpressionsLast30Days"
    )
    revenue_per_visitor: float | None = Field(default=None, alias="revenuePerVisitor")
    on_sale: bool | None = Field(default=None, alias="onSale")
    first_listed_for_sale_at: str | None = Field(default=None, alias="firstListedForSaleAt")
    x_handle: str | None = Field(default=None, alias="xHandle")


class TechStackItem(_ApiModel):
    slug: str
    category: str | None = None


class MarketingChannel(_ApiModel):
    slug: str
    category: str | None = None


class Cofounder(_ApiModel):
    x_handle: str | None = Field(default=None, alias="xHandle")
    x_name: str | None = Field(default=None, alias="xName")


class StartupInsights(_ApiModel):
    value_proposition: str | None = Field(default=None, alias="valueProposition")
    problem_solved: str | None = Field(default=None, alias="problemSolved")
    pricing_model: str | None = Field(default=None, alias="pricingModel")
    target_persona: str | None = Field(default=None, alias="targetPersona")
    business_type: str | None = Field(default=None, alias="businessType")
    estimated_user_count: int | None = Field(default=None, alias="estimatedUserCount")


class StartupDetail(StartupListItem):
    domain_rating: float | None = Field(default=None, alias="domainRating")
    x_follower_count: int | None = Field(default=None, alias="xFollowerCount")
    is_merchant_of_record: bool | None = Field(default=None, alias="isMerchantOfRecord")
    founder_message: str | None = Field(default=None, alias="founderMessage")
    startup_insights: StartupInsights | None = Field(default=None, alias="startupInsights")
    tech_stack: list[TechStackItem] = Field(default_factory=list, alias="techStack")
    marketing_channels: list[MarketingChannel] = Field(
        default_factory=list, alias="marketingChannels"
    )
    cofounders: list[Cofounder] = Field(default_factory=list)


class ListMeta(_ApiModel):
    total: int = 0
    page: int = 1
    limit: int = 10
    has_more: bool = Field(default=False, alias="hasMore")


class StartupListResponse(_ApiModel):
    data: list[StartupListItem] = Field(default_factory=list)
    meta: ListMeta = Field(default_factory=ListMeta)


def parse_detail_body(body: Any) -> StartupDetail:
    """Detail responses arrive as ``{"data": {...}}``; tolerate a bare object."""
    if isinstance(body, dict) and "data" in body and isinstance(body["data"], dict):
        return StartupDetail.model_validate(body["data"])
    return StartupDetail.model_validate(body)
