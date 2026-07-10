"""Scoring engine, dimensions, red flags, confidence, recommendation tests."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from app.analysis.context import ScreeningContext
from app.analysis.metrics import SnapshotInputs, compute_metrics
from app.analysis.recommend import decide
from app.analysis.red_flags import Flag, evaluate_red_flags
from app.analysis.scoring.dimensions import (
    score_revenue_scale,
    score_valuation_attractiveness,
)
from app.analysis.scoring.engine import DimensionScore, combine, interpolate
from app.enums import Recommendation, RedFlagCategory, Severity

AS_OF = date(2026, 7, 10)


def make_ctx(**overrides: Any) -> ScreeningContext:
    snap_kwargs = {
        "mrr_cents": 500000,
        "revenue_last_30d_cents": 520000,
        "revenue_total_cents": 9000000,
        "asking_price_cents": 12000000,
        "profit_margin_last_30d": 80.0,
        "growth_30d": 0.03,
        "active_subscriptions": 120,
        "customers": 150,
        "visitors_last_30d": 5000,
        "founded_date": date(2022, 1, 1),
        "as_of": AS_OF,
    }
    snap_kwargs.update(overrides.pop("snap", {}))
    snap = SnapshotInputs(**snap_kwargs)
    history = overrides.pop("history", [])
    ctx_kwargs: dict[str, Any] = {
        "slug": "test-co",
        "name": "TestCo",
        "snap": snap,
        "metrics": compute_metrics(snap, history),
        "category": "saas",
        "target_audience": "b2b",
        "payment_provider": "stripe",
        "history": history,
    }
    ctx_kwargs.update(overrides)
    return ScreeningContext(**ctx_kwargs)


# --- engine -------------------------------------------------------------------


def test_combine_renormalizes_and_penalizes_missing() -> None:
    dims = {
        "a": DimensionScore("a", 50, 80.0, "f"),
        "b": DimensionScore("b", 30, 60.0, "f"),
        "c": DimensionScore("c", 20, None, "f"),  # missing
    }
    result = combine(dims, penalty_per_missing=2.0, penalty_cap=10.0)
    # weighted mean over available: (50×80 + 30×60) / 80 = 72.5, minus 2 penalty
    assert result.overall == pytest.approx(70.5)
    assert result.missing_dimensions == ["c"]
    assert result.missing_data_penalty == 2.0
    assert result.weight_coverage == pytest.approx(0.8)


def test_combine_all_missing_scores_zero() -> None:
    dims = {"a": DimensionScore("a", 100, None, "f")}
    result = combine(dims, penalty_per_missing=2.0, penalty_cap=10.0)
    assert result.overall == 0.0
    assert result.weight_coverage == 0.0


def test_interpolate() -> None:
    points = [(0.0, 0.0), (10.0, 100.0)]
    assert interpolate(5.0, points) == 50.0
    assert interpolate(-1.0, points) == 0.0
    assert interpolate(11.0, points) == 100.0


# --- selected dimensions --------------------------------------------------------


def test_revenue_scale_log_mapping() -> None:
    # $5,000 MRR → (log10(5000)-2)/(log10(50000)-2) = 1.69897/2.69897 = 62.95
    ctx = make_ctx(snap={"mrr_cents": 500000})
    result = score_revenue_scale(ctx, 8)
    assert result.raw_score == pytest.approx(62.95, abs=0.05)
    assert score_revenue_scale(make_ctx(snap={"mrr_cents": None}), 8).raw_score is None
    assert score_revenue_scale(make_ctx(snap={"mrr_cents": 5000}), 8).raw_score == 0.0


def test_valuation_attractiveness_prefers_cheap() -> None:
    cheap = make_ctx(snap={"asking_price_cents": 5000000})   # ~0.8× annual revenue
    rich = make_ctx(snap={"asking_price_cents": 50000000})   # ~8× annual revenue
    s_cheap = score_valuation_attractiveness(cheap, 15).raw_score
    s_rich = score_valuation_attractiveness(rich, 15).raw_score
    assert s_cheap is not None and s_rich is not None
    assert s_cheap > 80 > s_rich
    missing = make_ctx(snap={"asking_price_cents": None})
    assert score_valuation_attractiveness(missing, 15).raw_score is None


# --- red flags -------------------------------------------------------------------


def rule_ids(ctx: ScreeningContext) -> set[str]:
    return {f.rule_id for f in evaluate_red_flags(ctx)}


def test_scraping_is_critical() -> None:
    ctx = make_ctx(description="API that scrapes Instagram profiles at scale")
    flags = evaluate_red_flags(ctx)
    scraping = next(f for f in flags if f.rule_id == "T01_scraping_dependency")
    assert scraping.severity == Severity.CRITICAL
    assert scraping.category == RedFlagCategory.TECHNICAL


def test_mrr_vs_lifetime_flag() -> None:
    # total $14,500 vs 30d $7,000 → maturity ratio ≈ 2.07 (< 3 ⇒ flag, ≥2 ⇒ high)
    ctx = make_ctx(
        snap={"revenue_total_cents": 1450000, "revenue_last_30d_cents": 700000,
              "mrr_cents": 680000}
    )
    flags = {f.rule_id: f for f in evaluate_red_flags(ctx)}
    assert flags["F01_mrr_vs_lifetime"].severity == Severity.HIGH
    # total $10,000 vs 30d $7,000 → ratio 1.4 → critical
    ctx2 = make_ctx(
        snap={"revenue_total_cents": 1000000, "revenue_last_30d_cents": 700000,
              "mrr_cents": 680000}
    )
    flags2 = {f.rule_id: f for f in evaluate_red_flags(ctx2)}
    assert flags2["F01_mrr_vs_lifetime"].severity == Severity.CRITICAL


def test_young_business_flag() -> None:
    ctx = make_ctx(snap={"founded_date": date(2026, 5, 25)})
    assert "F02_few_renewal_cycles" in rule_ids(ctx)


def test_annual_prepay_flag() -> None:
    # MRR $600 vs 30d $7,300 with 520 subs → annual prepay pattern
    ctx = make_ctx(
        snap={"mrr_cents": 60000, "revenue_last_30d_cents": 730000,
              "active_subscriptions": 520}
    )
    ids = rule_ids(ctx)
    assert "F08_annual_prepay" in ids
    assert "F05_mrr_r30_mismatch" in ids


def test_founder_brand_dependency_flag() -> None:
    ctx = make_ctx(
        x_follower_count=48000,
        marketing_channels=[{"slug": "x-twitter", "category": "social"}],
    )
    assert "L02_founder_brand_dependency" in rule_ids(ctx)


def test_brand_domain_mismatch_flag() -> None:
    ctx = make_ctx(website="https://getflowdesk.com")  # slug is test-co
    assert "L01_brand_inconsistency" in rule_ids(ctx)
    ok = make_ctx(website="https://test-co.io")
    assert "L01_brand_inconsistency" not in rule_ids(ok)


def test_concentrated_subscriptions_flag() -> None:
    ctx = make_ctx(snap={"active_subscriptions": 5, "mrr_cents": 500000})
    assert "F07_concentrated_subs" in rule_ids(ctx)


def test_overpriced_flag() -> None:
    ctx = make_ctx(snap={"asking_price_cents": 50000000, "growth_30d": 0.0})  # 8×
    assert "M04_overpriced" in rule_ids(ctx)


def test_clean_company_has_no_high_or_critical_flags() -> None:
    flags = evaluate_red_flags(make_ctx())
    assert not [f for f in flags if f.severity in (Severity.CRITICAL, Severity.HIGH)]


# --- recommendations ---------------------------------------------------------------

THRESHOLDS = {
    "buy_min_overall": 70.0,
    "buy_min_confidence": 55.0,
    "watch_min_overall": 40.0,
    "reject_below_overall": 40.0,
    "max_reasonable_revenue_multiple": 6.0,
}


def flag(severity: Severity) -> Flag:
    return Flag("X", RedFlagCategory.FINANCIAL, severity, "test")


def test_buy_requires_score_confidence_and_no_criticals() -> None:
    verdict = decide(78, 65, [], price_present=True, revenue_multiple=2.0,
                     thresholds=THRESHOLDS)
    assert verdict.recommendation == Recommendation.BUY


def test_critical_flag_caps_at_investigate() -> None:
    verdict = decide(85, 80, [flag(Severity.CRITICAL)], price_present=True,
                     revenue_multiple=1.0, thresholds=THRESHOLDS)
    assert verdict.recommendation == Recommendation.INVESTIGATE
    assert any("disproven" in c for c in verdict.change_conditions)


def test_two_criticals_reject() -> None:
    verdict = decide(85, 80, [flag(Severity.CRITICAL), flag(Severity.CRITICAL)],
                     price_present=True, revenue_multiple=1.0, thresholds=THRESHOLDS)
    assert verdict.recommendation == Recommendation.REJECT


def test_low_confidence_downgrades_buy_to_investigate() -> None:
    verdict = decide(78, 30, [], price_present=True, revenue_multiple=2.0,
                     thresholds=THRESHOLDS)
    assert verdict.recommendation == Recommendation.INVESTIGATE
    assert any("confidence" in r for r in verdict.reasons)


def test_excessive_multiple_rejects() -> None:
    verdict = decide(75, 70, [], price_present=True, revenue_multiple=8.0,
                     thresholds=THRESHOLDS)
    assert verdict.recommendation == Recommendation.REJECT


def test_low_score_rejects_and_explains_path_back() -> None:
    verdict = decide(25, 50, [], price_present=True, revenue_multiple=2.0,
                     thresholds=THRESHOLDS)
    assert verdict.recommendation == Recommendation.REJECT
    assert verdict.change_conditions


def test_mid_score_watches() -> None:
    verdict = decide(50, 50, [], price_present=True, revenue_multiple=2.0,
                     thresholds=THRESHOLDS)
    assert verdict.recommendation == Recommendation.WATCH
