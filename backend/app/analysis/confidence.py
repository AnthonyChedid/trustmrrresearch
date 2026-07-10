"""Research-confidence model (spec §14).

An attractive score built on thin evidence must rank below a slightly less
attractive score with solid evidence; the confidence score captures the
evidence side. Components are 0–100 and combined with configurable weights
(config/scoring.yaml → confidence).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.analysis.context import ScreeningContext
from app.analysis.scoring.engine import interpolate
from app.enums import Confidence, FieldStatus

KEY_FIELDS = (
    "mrr_cents", "revenue_last_30d_cents", "revenue_total_cents", "asking_price_cents",
    "profit_margin_last_30d", "growth_30d", "active_subscriptions", "customers",
    "visitors_last_30d", "on_sale",
)  # fmt: skip


@dataclass
class ConfidenceResult:
    score: float
    level: Confidence
    components: dict[str, dict[str, Any]]

    def as_json(self) -> dict[str, Any]:
        return {"score": self.score, "level": self.level, "components": self.components}


def _level(score: float) -> Confidence:
    if score >= 70:
        return Confidence.HIGH
    if score >= 45:
        return Confidence.MEDIUM
    if score >= 25:
        return Confidence.LOW
    return Confidence.UNKNOWN


def compute_confidence(
    ctx: ScreeningContext,
    field_status: dict[str, str],
    weights: dict[str, float],
) -> ConfidenceResult:
    components: dict[str, dict[str, Any]] = {}

    def add(key: str, score: float, detail: str) -> None:
        components[key] = {
            "score": round(score, 1),
            "weight": weights.get(key, 0.0),
            "detail": detail,
        }

    present = sum(
        1
        for f in KEY_FIELDS
        if field_status.get(f) in (FieldStatus.VALUE, FieldStatus.UNVERIFIED)
    )
    add(
        "field_completeness",
        present / len(KEY_FIELDS) * 100,
        f"{present}/{len(KEY_FIELDS)} key listing fields present",
    )

    depth = interpolate(
        float(ctx.snapshot_count), [(1, 20), (2, 40), (3, 60), (6, 80), (10, 95)]
    )
    if ctx.snapshot_span_days > 30:
        depth = min(depth + 5, 100)
    add(
        "snapshot_depth",
        depth,
        f"{ctx.snapshot_count} snapshot(s) spanning {ctx.snapshot_span_days:.0f} days",
    )

    age = ctx.metrics.value("business_age_months")
    rm = ctx.metrics.value("revenue_maturity_ratio")
    cycles = min(x for x in (age, rm) if x is not None) if (age or rm) else None
    if cycles is None:
        add("renewal_periods", 10, "no evidence of any completed renewal cycle")
    else:
        add(
            "renewal_periods",
            interpolate(cycles, [(0, 10), (1, 25), (3, 50), (6, 70), (12, 90)]),
            f"~{cycles:.0f} months of renewal evidence (min of age and revenue maturity)",
        )

    n_sources = ctx.independent_source_count
    add(
        "independent_sources",
        interpolate(float(n_sources), [(0, 10), (1, 40), (3, 70), (5, 85), (8, 95)]),
        f"{n_sources} independent (non-first-party) research sources",
    )

    if n_sources == 0:
        add("source_agreement", 25, "no independent sources to compare against")
    elif ctx.contradiction_count > 0:
        add(
            "source_agreement",
            max(10, 60 - 15 * ctx.contradiction_count),
            f"{ctx.contradiction_count} contradiction(s) between sources",
        )
    else:
        add("source_agreement", 65, "no contradictions found between collected sources")

    margin_status = field_status.get("profit_margin_last_30d")
    if margin_status == FieldStatus.UNVERIFIED:
        add("cost_evidence", 40, "seller-reported margin only; no verified cost data")
    elif margin_status == FieldStatus.VALUE:
        add("cost_evidence", 60, "margin present")
    else:
        add("cost_evidence", 10, "no cost or margin information at all")

    tech_score = 20.0
    detail = "no technical information"
    if ctx.tech_stack:
        tech_score, detail = 50.0, f"declared tech stack ({len(ctx.tech_stack)} items)"
        if ctx.details_synced:
            tech_score, detail = 60.0, detail + "; detail endpoint synced"
    add("technical_evidence", tech_score, detail)

    legal_score = 10.0
    legal_bits: list[str] = []
    if ctx.country:
        legal_score += 15
        legal_bits.append("country known")
    if ctx.website:
        legal_score += 10
        legal_bits.append("website known")
    add(
        "legal_evidence",
        min(legal_score, 40),
        ", ".join(legal_bits) or "no ownership evidence — API provides none",
    )

    total_weight = sum(weights.values()) or 100.0
    score = round(
        sum(c["score"] * weights.get(k, 0.0) for k, c in components.items()) / total_weight, 2
    )
    return ConfidenceResult(score=score, level=_level(score), components=components)
