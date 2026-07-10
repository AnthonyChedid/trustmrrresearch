"""Shared screening context passed to dimension scorers, red flags, and MENA/fit."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.analysis.metrics import MetricSet, SnapshotInputs


@dataclass
class ScreeningContext:
    slug: str
    name: str
    snap: SnapshotInputs
    metrics: MetricSet
    description: str | None = None
    website: str | None = None
    country: str | None = None
    category: str | None = None
    target_audience: str | None = None
    payment_provider: str | None = None
    is_merchant_of_record: bool | None = None
    x_follower_count: int | None = None
    founder_message: str | None = None
    tech_stack: list[dict[str, Any]] = field(default_factory=list)
    marketing_channels: list[dict[str, Any]] = field(default_factory=list)
    startup_insights: dict[str, Any] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)
    snapshot_count: int = 1
    snapshot_span_days: float = 0.0
    validation_warnings: list[dict[str, str]] = field(default_factory=list)
    details_synced: bool = False
    independent_source_count: int = 0
    contradiction_count: int = 0

    # -- convenience accessors -------------------------------------------------

    @property
    def tech_slugs(self) -> set[str]:
        return {t.get("slug", "").lower() for t in self.tech_stack}

    @property
    def channel_slugs(self) -> set[str]:
        return {c.get("slug", "").lower() for c in self.marketing_channels}

    @property
    def channel_categories(self) -> set[str]:
        return {str(c.get("category", "")).lower() for c in self.marketing_channels}

    def text_blob(self) -> str:
        """All seller-provided text, lower-cased, for keyword rules.

        This is untrusted seller content — it is only ever pattern-matched,
        never executed or treated as instructions.
        """
        insights = " ".join(str(v) for v in self.startup_insights.values() if v)
        return " ".join(
            filter(None, [self.description, self.founder_message, insights])
        ).lower()
