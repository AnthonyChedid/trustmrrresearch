"""Domain enums shared across persistence, analysis, and presentation layers."""

from __future__ import annotations

from enum import StrEnum


class FieldStatus(StrEnum):
    """Distinguishes a real zero from absent/invalid data (spec: missing != 0)."""

    VALUE = "value"
    MISSING = "missing"
    NOT_APPLICABLE = "not_applicable"
    INVALID = "invalid"
    UNVERIFIED = "unverified"


class SaleStatus(StrEnum):
    FOR_SALE = "for_sale"
    NOT_FOR_SALE = "not_for_sale"
    UNKNOWN = "unknown"


class SyncMode(StrEnum):
    INCREMENTAL = "incremental"
    FULL = "full"
    FIXTURES = "fixtures"
    DRY_RUN = "dry_run"


class RunStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    PARTIAL = "partial"


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "informational"


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    UNKNOWN = "unknown"


class FactType(StrEnum):
    VERIFIED_FACT = "verified_fact"
    SELLER_CLAIM = "seller_claim"
    CALCULATED = "calculated"
    ASSUMPTION = "assumption"
    ANALYST_JUDGMENT = "analyst_judgment"
    UNKNOWN = "unknown"


class Recommendation(StrEnum):
    BUY = "buy"
    INVESTIGATE = "investigate"
    WATCH = "watch"
    REJECT = "reject"


class RedFlagCategory(StrEnum):
    FINANCIAL = "financial"
    TECHNICAL = "technical"
    LEGAL_OPERATIONAL = "legal_operational"
    MARKET = "market"
    DATA_QUALITY = "data_quality"


class SourceType(StrEnum):
    COMPANY_WEBSITE = "company_website"
    PRICING_PAGE = "pricing_page"
    TERMS_PAGE = "terms_page"
    PRIVACY_PAGE = "privacy_page"
    DOCUMENTATION = "documentation"
    SEARCH_RESULT = "search_result"
    REVIEW_SITE = "review_site"
    SOCIAL_PROFILE = "social_profile"
    TRUSTMRR_LISTING = "trustmrr_listing"
    OTHER = "other"


class SourceStatus(StrEnum):
    FETCHED = "fetched"
    FAILED = "failed"
    BLOCKED_ROBOTS = "blocked_robots"
    BLOCKED_SECURITY = "blocked_security"
    SKIPPED = "skipped"


class ResearchTaskStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
