"""Ranking families (spec §15), computed from persisted Score rows.

Companies without an asking price never appear in budget-tier rankings.
Speculative rankings are explicitly labelled.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.db.models import Score, Startup
from app.enums import Severity


@dataclass
class RankedEntry:
    startup: Startup
    score: Score
    sort_value: float

    def as_json(self) -> dict[str, Any]:
        return {
            "slug": self.startup.slug,
            "name": self.startup.name,
            "overall_score": self.score.overall_score,
            "confidence_score": self.score.confidence_score,
            "mena_score": self.score.mena_score,
            "operator_fit_score": self.score.operator_fit_score,
            "recommendation": self.score.recommendation,
            "budget_tier": self.score.budget_tier,
            "sort_value": round(self.sort_value, 2),
        }


def _dim(score: Score, key: str) -> float | None:
    dim = score.dimension_scores.get(key)
    return dim.get("raw_score") if dim else None


def _critical_count(flags_by_startup: dict[int, list[str]], startup_id: int) -> int:
    return len([s for s in flags_by_startup.get(startup_id, []) if s == Severity.CRITICAL])


def build_rankings(
    pairs: list[tuple[Startup, Score]],
    flag_severities: dict[int, list[str]],
    tier_keys: list[str],
) -> dict[str, list[RankedEntry]]:
    """Return every ranking family. ``flag_severities`` maps startup_id -> severities."""

    def ranked(
        entries: list[tuple[Startup, Score, float]], reverse: bool = True
    ) -> list[RankedEntry]:
        entries.sort(key=lambda e: e[2], reverse=reverse)
        return [RankedEntry(s, sc, v) for s, sc, v in entries]

    rankings: dict[str, list[RankedEntry]] = {}

    rankings["best_overall"] = ranked(
        [(s, sc, sc.overall_score) for s, sc in pairs]
    )

    for tier_key in tier_keys:
        rankings[f"tier:{tier_key}"] = ranked(
            [
                (s, sc, sc.overall_score)
                for s, sc in pairs
                if sc.budget_tier == tier_key and s.asking_price_cents is not None
            ]
        )

    rankings["best_mena"] = ranked(
        [(s, sc, sc.mena_score or 0) for s, sc in pairs if sc.mena_score is not None]
    )

    # Global SaaS operable from Lebanon: blend of operator fit and overall quality.
    rankings["best_global_from_lebanon"] = ranked(
        [
            (s, sc, 0.5 * (sc.operator_fit_score or 0) + 0.5 * sc.overall_score)
            for s, sc in pairs
        ]
    )

    # Technical turnaround: sound business, weak current technical posture the
    # buyer could fix — low tech score, decent valuation and fit.
    turnaround: list[tuple[Startup, Score, float]] = []
    for s, sc in pairs:
        tech = _dim(sc, "technical_provider_risk")
        valuation = _dim(sc, "valuation_attractiveness")
        fit = sc.operator_fit_score
        if tech is None or valuation is None or fit is None:
            continue
        if sc.overall_score < 40:
            continue
        turnaround.append((s, sc, (100 - tech) * 0.4 + fit * 0.3 + valuation * 0.3))
    rankings["best_technical_turnaround"] = ranked(turnaround)

    rankings["best_value"] = ranked(
        [
            (s, sc, _dim(sc, "valuation_attractiveness") or 0)
            for s, sc in pairs
            if sc.overall_score >= 50 and _dim(sc, "valuation_attractiveness") is not None
        ]
    )

    lowest_risk: list[tuple[Startup, Score, float]] = []
    for s, sc in pairs:
        severities = flag_severities.get(s.id, [])
        penalty = (
            40 * severities.count(Severity.CRITICAL)
            + 15 * severities.count(Severity.HIGH)
            + 5 * severities.count(Severity.MEDIUM)
        )
        risk_score = max(0.0, 100.0 - penalty)
        blended = 0.5 * risk_score + 0.3 * sc.confidence_score + 0.2 * sc.overall_score
        lowest_risk.append((s, sc, blended))
    rankings["lowest_risk"] = ranked(lowest_risk)

    # Speculative upside: strong growth+valuation where confidence is LOW —
    # explicitly labelled speculative everywhere it is displayed.
    speculative: list[tuple[Startup, Score, float]] = []
    for s, sc in pairs:
        growth = _dim(sc, "growth_quality")
        valuation = _dim(sc, "valuation_attractiveness")
        if growth is None or valuation is None:
            continue
        if sc.confidence_score >= 55 or _critical_count(flag_severities, s.id) >= 2:
            continue
        speculative.append((s, sc, growth * 0.6 + valuation * 0.4))
    rankings["highest_upside_speculative"] = ranked(speculative)

    return rankings
