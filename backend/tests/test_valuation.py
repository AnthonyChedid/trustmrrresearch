"""Valuation scenario engine tests with hand-checked values (spec §17, §32.13)."""

from __future__ import annotations

import pytest

from app.analysis.deal_structure import recommend_deal_structure, render_structure_text
from app.analysis.diligence import build_checklist
from app.analysis.valuation import (
    DISCLAIMER,
    ScenarioAssumptions,
    break_even_churn,
    break_even_gross_margin,
    build_scenarios,
    max_rational_price,
    run_scenario,
)

STEADY = ScenarioAssumptions(
    name="steady",
    monthly_churn=0.0,
    monthly_new_mrr_growth=0.0,
    gross_margin=0.80,
    monthly_fixed_opex_usd=0.0,
    payment_processing_rate=0.0,
)


def test_steady_state_hand_checked() -> None:
    # $1,000 MRR, 80% margin, no churn/growth/opex -> $800/month cash.
    result = run_scenario(1000.0, 24000.0, STEADY, months=36)
    assert result.monthly_cash_flows[0] == pytest.approx(800.0)
    # payback: 24,000 / 800 = month 30
    assert result.payback_month == 30
    # 36 months x 800 - 24,000 = 4,800
    assert result.cumulative_cash_36m == pytest.approx(4800.0)
    # MOIC: total inflows 28,800 / 24,000 = 1.2
    assert result.moic_36m == pytest.approx(1.2)
    assert result.cash_on_cash_36m == pytest.approx(0.2)
    assert result.irr_annual is not None and result.irr_annual > 0


def test_churn_decays_mrr() -> None:
    churny = ScenarioAssumptions(
        name="churny", monthly_churn=0.05, monthly_new_mrr_growth=0.0,
        gross_margin=0.8, monthly_fixed_opex_usd=0.0, payment_processing_rate=0.0,
    )
    result = run_scenario(1000.0, 10000.0, churny, months=36)
    # 1000 × 0.95^36 = 157.6
    assert result.ending_mrr_usd == pytest.approx(1000 * 0.95**36, rel=0.001)
    assert result.monthly_cash_flows[0] == pytest.approx(1000 * 0.95 * 0.8)


def test_never_recovering_investment_has_no_payback_or_irr() -> None:
    result = run_scenario(100.0, 1_000_000.0, STEADY, months=36)
    assert result.payback_month is None
    assert result.cumulative_cash_36m < 0
    assert result.irr_annual is None  # mathematically meaningless


def test_break_even_churn_brackets() -> None:
    # near-free deal survives even the 60% churn bracket cap
    assert break_even_churn(1000.0, 100.0, STEADY) == 0.6
    # absurd price is underwater even at zero churn
    assert break_even_churn(1000.0, 10_000_000.0, STEADY) is None
    # mid case: monotonic bisection result within (0, 0.6)
    churn = break_even_churn(1000.0, 20000.0, STEADY)
    assert churn is not None and 0.0 < churn < 0.6


def test_break_even_margin() -> None:
    # $24,000 price, $1,000 MRR steady: need 24,000/36,000 = 66.67% margin
    margin = break_even_gross_margin(1000.0, 24000.0, STEADY)
    assert margin == pytest.approx(0.6667, abs=0.001)
    assert break_even_gross_margin(100.0, 10_000_000.0, STEADY) is None


def test_max_rational_price_hand_checked() -> None:
    # steady $1,000 MRR at 80% margin -> $800/month; 30-month target -> $24,000
    price = max_rational_price(1000.0, STEADY, target_payback_months=30)
    assert price == pytest.approx(24000.0, rel=0.001)


def test_build_scenarios_labels_and_ordering() -> None:
    cfg = {
        "bear_monthly_churn": 0.05, "base_monthly_churn": 0.03, "bull_monthly_churn": 0.015,
        "bear_monthly_new_mrr_growth": -0.01, "base_monthly_new_mrr_growth": 0.01,
        "bull_monthly_new_mrr_growth": 0.03, "default_gross_margin": 0.8,
        "bear_gross_margin": 0.65, "bull_gross_margin": 0.9,
        "monthly_fixed_opex_usd": 150, "payment_processing_rate": 0.035,
        "target_payback_months": 30,
    }
    result = build_scenarios(5000.0, 100000.0, cfg, seller_margin_pct=82)
    assert set(result["scenarios"]) == {"bear", "base", "bull"}
    assert result["disclaimer"] == DISCLAIMER
    bear = result["scenarios"]["bear"]["cumulative_cash_36m"]
    bull = result["scenarios"]["bull"]["cumulative_cash_36m"]
    assert bull > bear
    # seller margin (82%) capped at 90% used for base
    assert result["scenarios"]["base"]["assumptions"]["gross_margin"] == pytest.approx(0.82)
    assert result["inputs"]["seller_margin_note"] == "seller-reported, unverified"


# --- deal structure -----------------------------------------------------------


def test_deal_structure_shifts_risk_to_milestones() -> None:
    clean = recommend_deal_structure(20000.0, 3000.0, [], "stripe")
    risky = recommend_deal_structure(
        20000.0, 3000.0, ["T01_scraping_dependency", "L02_founder_brand_dependency"], "stripe"
    )
    clean_upfront = clean["rationale"]["upfront_pct"]
    risky_upfront = risky["rationale"]["upfront_pct"]
    assert risky_upfront < clean_upfront
    total = sum(c.get("amount_usd", 0) for c in risky["components"] if c.get("amount_usd"))
    assert total == pytest.approx(20000.0, abs=2)
    assert "not legal advice" in risky["disclaimer"].lower()
    text = render_structure_text(risky)
    assert "Recommended structure" in text and "$" in text


def test_deal_structure_requires_price() -> None:
    result = recommend_deal_structure(None, 3000.0, [], "stripe")
    assert result["available"] is False


# --- diligence ------------------------------------------------------------------


def test_checklist_tailored_to_flags_and_missing_fields() -> None:
    result = build_checklist(
        ["T01_scraping_dependency", "F08_annual_prepay"],
        ["profit_margin_last_30d"],
    )
    specific = " ".join(result["company_specific_items"])
    assert "legality" in specific  # scraping item
    assert "Annual-prepay" in specific or "annual" in specific.lower()
    assert "cost breakdown" in specific
    assert result["total_items"] > 40
    for area in ("financial", "technical", "legal", "operational"):
        assert result["areas"][area]
