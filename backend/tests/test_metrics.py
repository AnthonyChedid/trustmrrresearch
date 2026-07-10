"""Financial-formula tests with hand-calculated expected values (spec §32.13)."""

from __future__ import annotations

from datetime import date

import pytest

from app.analysis.metrics import SnapshotInputs, business_age_months, compute_metrics

# FlowMetric fixture: MRR $8,200; 30d revenue $8,450; total $310,000;
# asking $260,000; margin 82%; 214 subs; 380 customers; 12,400 visitors.
FLOW = SnapshotInputs(
    mrr_cents=820000,
    revenue_last_30d_cents=845000,
    revenue_total_cents=31000000,
    asking_price_cents=26000000,
    profit_margin_last_30d=82,
    growth_30d=0.03,
    active_subscriptions=214,
    customers=380,
    visitors_last_30d=12400,
    founded_date=date(2019, 3, 12),
    as_of=date(2026, 7, 10),
)


def test_annualization_hand_checked() -> None:
    m = compute_metrics(FLOW)
    assert m.value("annualized_mrr_usd") == pytest.approx(8200 * 12)  # 98,400
    assert m.value("annualized_revenue_usd") == pytest.approx(8450 * 12)  # 101,400
    # 101,400 × 0.82 = 83,148
    assert m.value("annualized_profit_usd") == pytest.approx(83148.0)


def test_multiples_hand_checked() -> None:
    m = compute_metrics(FLOW)
    # 260,000 / 101,400 = 2.5641... -> 2.56
    assert m.value("price_to_annual_revenue") == pytest.approx(2.56, abs=0.005)
    # 260,000 / 83,148 = 3.1269 -> 3.13
    assert m.value("price_to_annual_profit") == pytest.approx(3.13, abs=0.005)
    # 260,000 / 8,200 = 31.7 months
    assert m.value("price_to_mrr_months") == pytest.approx(31.7, abs=0.05)


def test_unit_economics_hand_checked() -> None:
    m = compute_metrics(FLOW)
    # 8,200 / 214 = 38.3178 -> 38.32
    assert m.value("avg_revenue_per_subscription_usd") == pytest.approx(38.32, abs=0.005)
    # 8,450 / 380 = 22.2368 -> 22.24
    assert m.value("avg_revenue_per_customer_usd") == pytest.approx(22.24, abs=0.005)
    # 8,450 / 12,400 = 0.6815
    assert m.value("revenue_per_visitor_usd") == pytest.approx(0.6815, abs=0.0005)
    # 100/214 = 0.47%
    assert m.value("customer_concentration_proxy_pct") == pytest.approx(0.47, abs=0.005)


def test_payback_ladder_hand_checked() -> None:
    m = compute_metrics(FLOW)
    # 260,000 / 8,450 = 30.769 -> 30.8
    assert m.value("payback_months_gross") == pytest.approx(30.8, abs=0.05)
    # at 70% margin: 260,000 / (8,450 × 0.7) = 43.955 -> 44.0
    assert m.value("payback_months_at_70pct_margin") == pytest.approx(44.0, abs=0.05)
    # at 50%: 260,000 / 4,225 = 61.5
    assert m.value("payback_months_at_50pct_margin") == pytest.approx(61.5, abs=0.05)


def test_maturity_ratios_hand_checked() -> None:
    m = compute_metrics(FLOW)
    # 310,000 / 8,450 = 36.686 -> 36.7 months of current scale
    assert m.value("revenue_maturity_ratio") == pytest.approx(36.7, abs=0.05)
    # 310,000 / 8,200 = 37.8
    assert m.value("subscription_maturity_proxy") == pytest.approx(37.8, abs=0.05)


def test_business_age() -> None:
    assert business_age_months(date(2026, 1, 10), date(2026, 7, 10)) == pytest.approx(
        5.9, abs=0.1
    )
    assert business_age_months(None, date(2026, 7, 10)) is None
    # future founded date is invalid
    assert business_age_months(date(2027, 1, 1), date(2026, 7, 10)) is None


def test_downside_and_breakeven_are_labelled_assumptions() -> None:
    m = compute_metrics(FLOW, bear_monthly_churn=0.05, default_gross_margin=0.8,
                        target_payback_months=30)
    # 8,200 × 0.95^6 = 8,200 × 0.7351 = 6027.7
    assert m.value("estimated_downside_mrr_usd") == pytest.approx(6027.66, abs=0.5)
    assert "ASSUMPTION" in (m["estimated_downside_mrr_usd"].note or "")
    # 8,450 × 0.8 × 30 = 202,800
    assert m.value("break_even_price_usd") == pytest.approx(202800.0)


def test_missing_inputs_yield_unavailable_not_zero() -> None:
    m = compute_metrics(SnapshotInputs())
    for key in (
        "annualized_mrr_usd",
        "price_to_annual_revenue",
        "payback_months_gross",
        "revenue_maturity_ratio",
        "avg_revenue_per_subscription_usd",
    ):
        assert m[key].available is False
        assert m[key].value is None
        assert m.value(key) is None


def test_zero_denominator_is_unavailable() -> None:
    m = compute_metrics(
        SnapshotInputs(asking_price_cents=100000, revenue_last_30d_cents=0, mrr_cents=0)
    )
    assert m["price_to_annual_revenue"].available is False
    assert "zero" in (m["price_to_annual_revenue"].note or "")


def test_volatility_requires_three_snapshots() -> None:
    history = [{"mrr_cents": 100000}, {"mrr_cents": 110000}]
    m = compute_metrics(FLOW, history)
    assert m["mrr_volatility"].available is False
    history.append({"mrr_cents": 90000})
    m = compute_metrics(FLOW, history)
    # mean=100000, pstdev = sqrt(((0)^2+(10000)^2+(-10000)^2)/3) = 8164.97
    assert m.value("mrr_volatility") == pytest.approx(0.0816, abs=0.0005)


def test_price_change_history() -> None:
    history = [
        {"asking_price_cents": 10000000},
        {"asking_price_cents": 10000000},
        {"asking_price_cents": 7500000},
    ]
    m = compute_metrics(FLOW, history)
    result = m["price_change_history"]
    assert result.value == 1.0
    assert result.inputs["changes"][0]["change_pct"] == -25.0
