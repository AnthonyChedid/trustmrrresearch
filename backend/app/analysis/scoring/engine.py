"""Deterministic scoring engine (spec §7).

The engine is pure: dimensions produce 0–100 raw scores (or ``None`` when the
inputs are missing), the engine combines them with configured weights, and
missing dimensions incur an explicit configurable penalty instead of being
silently treated as zero. Every intermediate value is preserved for audit.
No LLM is involved anywhere in scoring.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any


@dataclass
class DimensionScore:
    key: str
    weight: float
    raw_score: float | None  # 0-100, None = not scorable with available data
    formula: str
    inputs: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    weighted_score: float | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "weight": self.weight,
            "raw_score": self.raw_score,
            "weighted_score": self.weighted_score,
            "formula": self.formula,
            "inputs": self.inputs,
            "notes": self.notes,
            "available": self.raw_score is not None,
        }


@dataclass
class OverallScore:
    overall: float
    dimensions: dict[str, DimensionScore]
    missing_dimensions: list[str]
    missing_data_penalty: float
    weight_coverage: float  # fraction of total weight that was scorable

    def as_json(self) -> dict[str, Any]:
        return {
            "overall": self.overall,
            "missing_dimensions": self.missing_dimensions,
            "missing_data_penalty": self.missing_data_penalty,
            "weight_coverage": self.weight_coverage,
            "dimensions": {k: d.as_json() for k, d in self.dimensions.items()},
        }


def clamp(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, value))


def combine(
    dimensions: dict[str, DimensionScore],
    *,
    penalty_per_missing: float,
    penalty_cap: float,
) -> OverallScore:
    """Weighted mean over the *available* dimensions, then a missing-data penalty.

    overall = Σ(weightᵢ × rawᵢ) / Σ(weightᵢ, available)  −  min(cap, missing × penalty)
    """
    total_weight = sum(d.weight for d in dimensions.values())
    available = {k: d for k, d in dimensions.items() if d.raw_score is not None}
    missing = sorted(set(dimensions) - set(available))
    for d in dimensions.values():
        d.weighted_score = (
            round(d.weight * d.raw_score / 100, 3) if d.raw_score is not None else None
        )
    if not available:
        return OverallScore(0.0, dimensions, missing, 0.0, 0.0)

    covered_weight = sum(d.weight for d in available.values())
    weighted_mean = sum(d.weight * (d.raw_score or 0) for d in available.values()) / covered_weight
    penalty = min(penalty_cap, penalty_per_missing * len(missing))
    return OverallScore(
        overall=round(clamp(weighted_mean - penalty), 2),
        dimensions=dimensions,
        missing_dimensions=missing,
        missing_data_penalty=penalty,
        weight_coverage=round(covered_weight / total_weight, 4) if total_weight else 0.0,
    )


def interpolate(value: float, points: list[tuple[float, float]]) -> float:
    """Piecewise-linear mapping through (input, score) points sorted by input."""
    if value <= points[0][0]:
        return points[0][1]
    if value >= points[-1][0]:
        return points[-1][1]
    for (x1, y1), (x2, y2) in itertools.pairwise(points):
        if x1 <= value <= x2:
            if x2 == x1:
                return y2
            return y1 + (y2 - y1) * (value - x1) / (x2 - x1)
    return points[-1][1]
