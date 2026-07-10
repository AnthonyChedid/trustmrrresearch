"""Load and validate the scoring configuration (config/scoring.yaml).

DB-level overrides saved from the Settings UI (AppSetting rows keyed
``scoring.*``) are applied on top of the file, so weights/tiers/thresholds can
be changed without code edits or file access.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.config import get_settings

REQUIRED_DIMENSIONS = (
    "revenue_quality",
    "revenue_scale",
    "growth_quality",
    "profitability",
    "valuation_attractiveness",
    "customer_diversification",
    "business_maturity",
    "operational_simplicity",
    "technical_provider_risk",
    "mena_suitability",
    "operator_fit",
)


@dataclass(frozen=True)
class BudgetTier:
    key: str
    label: str
    min_usd: float
    max_usd: float | None  # None = unbounded

    def contains(self, price_usd: float) -> bool:
        if price_usd < self.min_usd:
            return False
        return self.max_usd is None or price_usd < self.max_usd


@dataclass(frozen=True)
class ScoringConfig:
    model_version: str
    weights: dict[str, float]
    budget_tiers: tuple[BudgetTier, ...]
    missing_penalty_per_dimension: float
    missing_penalty_cap: float
    recommendation: dict[str, float]
    confidence_weights: dict[str, float]
    valuation: dict[str, float]
    research: dict[str, float] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)

    def tier_for_price(self, price_usd: float | None) -> BudgetTier | None:
        if price_usd is None:
            return None
        for tier in self.budget_tiers:
            if tier.contains(price_usd):
                return tier
        return None


class ScoringConfigError(ValueError):
    pass


def _validate_weights(weights: dict[str, float]) -> None:
    missing = [d for d in REQUIRED_DIMENSIONS if d not in weights]
    if missing:
        raise ScoringConfigError(f"scoring.yaml missing weight(s): {', '.join(missing)}")
    total = sum(weights.values())
    if not math.isclose(total, 100.0, abs_tol=0.01):
        raise ScoringConfigError(f"scoring weights must sum to 100, got {total}")


def _parse(data: dict[str, Any]) -> ScoringConfig:
    weights = {k: float(v) for k, v in dict(data.get("weights", {})).items()}
    _validate_weights(weights)

    tiers: list[BudgetTier] = []
    for t in data.get("budget_tiers", []):
        tiers.append(
            BudgetTier(
                key=str(t["key"]),
                label=str(t["label"]),
                min_usd=float(t.get("min", 0)),
                max_usd=float(t["max"]) if t.get("max") is not None else None,
            )
        )
    if not tiers:
        raise ScoringConfigError("scoring.yaml must define at least one budget tier")

    md = data.get("missing_data", {})
    return ScoringConfig(
        model_version=str(data.get("model_version", "0")),
        weights=weights,
        budget_tiers=tuple(tiers),
        missing_penalty_per_dimension=float(md.get("penalty_per_missing_dimension", 2.0)),
        missing_penalty_cap=float(md.get("penalty_cap", 10.0)),
        recommendation={k: float(v) for k, v in dict(data.get("recommendation", {})).items()},
        confidence_weights={k: float(v) for k, v in dict(data.get("confidence", {})).items()},
        valuation={k: float(v) for k, v in dict(data.get("valuation", {})).items()},
        research={k: float(v) for k, v in dict(data.get("research", {})).items()},
        raw=data,
    )


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_scoring_config(
    path: str | Path | None = None, overrides: dict[str, Any] | None = None
) -> ScoringConfig:
    cfg_path = Path(path) if path else get_settings().resolve_path(
        get_settings().scoring_config_path
    )
    if not cfg_path.exists():
        raise ScoringConfigError(
            f"Scoring config not found at {cfg_path}. "
            "Copy config/scoring.yaml from the repository or set SCORING_CONFIG_PATH."
        )
    with cfg_path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if overrides:
        data = _deep_merge(data, overrides)
    return _parse(data)
