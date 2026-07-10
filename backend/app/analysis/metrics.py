"""Calculated financial metrics (spec §8).

Every metric is returned as a :class:`MetricResult` carrying its formula,
inputs, and availability. A metric whose inputs are missing is reported
``unavailable`` — values are never fabricated (spec §34). Money math uses
``Decimal``; inputs arrive as integer USD cents.

All formulas are documented in docs/SCORING_MODEL.md and verified by
hand-calculated examples in tests/test_metrics.py.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from statistics import mean, pstdev
from typing import Any

CENT = Decimal("0.01")
MARGIN_LADDER = (90, 80, 70, 60, 50)


@dataclass(frozen=True)
class MetricResult:
    key: str
    value: float | None
    formula: str
    inputs: dict[str, Any] = field(default_factory=dict)
    available: bool = True
    note: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "formula": self.formula,
            "inputs": self.inputs,
            "available": self.available,
            "note": self.note,
        }


@dataclass(frozen=True)
class SnapshotInputs:
    """Plain-value view of one financial snapshot (cents / raw units)."""

    mrr_cents: int | None = None
    revenue_last_30d_cents: int | None = None
    revenue_total_cents: int | None = None
    asking_price_cents: int | None = None
    profit_margin_last_30d: float | None = None
    growth_30d: float | None = None
    growth_mrr_30d: float | None = None
    active_subscriptions: int | None = None
    customers: int | None = None
    visitors_last_30d: int | None = None
    founded_date: date | None = None
    as_of: date | None = None


class MetricSet(dict[str, MetricResult]):
    def value(self, key: str) -> float | None:
        result = self.get(key)
        return result.value if result and result.available else None

    def as_json(self) -> dict[str, Any]:
        return {k: v.as_json() for k, v in self.items()}


def _usd(cents: int | None) -> Decimal | None:
    return None if cents is None else (Decimal(cents) / 100).quantize(CENT, ROUND_HALF_UP)


def _unavailable(key: str, formula: str, note: str) -> MetricResult:
    return MetricResult(key=key, value=None, formula=formula, available=False, note=note)


def _ratio(
    key: str,
    formula: str,
    numerator: Decimal | None,
    denominator: Decimal | None,
    inputs: dict[str, Any],
    places: int = 4,
    note: str | None = None,
) -> MetricResult:
    if numerator is None or denominator is None:
        return _unavailable(key, formula, "missing input(s)")
    if denominator == 0:
        return _unavailable(key, formula, "denominator is zero")
    value = float(round(numerator / denominator, places))
    return MetricResult(key=key, value=value, formula=formula, inputs=inputs, note=note)


def business_age_months(founded: date | None, as_of: date) -> float | None:
    if founded is None or founded > as_of:
        return None
    return round((as_of - founded).days / 30.44, 1)


def compute_metrics(
    snap: SnapshotInputs,
    history: list[dict[str, Any]] | None = None,
    *,
    bear_monthly_churn: float = 0.05,
    default_gross_margin: float = 0.80,
    target_payback_months: float = 30.0,
) -> MetricSet:
    """Compute every §8 metric that the inputs support.

    ``history`` is a chronological list of prior snapshot value dicts (oldest
    first) used for volatility / consistency / price-change metrics.
    """
    m = MetricSet()
    as_of = snap.as_of or date.today()

    mrr = _usd(snap.mrr_cents)
    r30 = _usd(snap.revenue_last_30d_cents)
    total = _usd(snap.revenue_total_cents)
    price = _usd(snap.asking_price_cents)
    margin_pct = snap.profit_margin_last_30d

    # --- annualization ---------------------------------------------------------
    m["annualized_mrr_usd"] = (
        MetricResult(
            "annualized_mrr_usd",
            float(mrr * 12),
            "MRR × 12",
            {"mrr_usd": float(mrr)},
        )
        if mrr is not None
        else _unavailable("annualized_mrr_usd", "MRR × 12", "MRR missing")
    )
    m["annualized_revenue_usd"] = (
        MetricResult(
            "annualized_revenue_usd",
            float(r30 * 12),
            "last-30-day revenue × 12",
            {"revenue_30d_usd": float(r30)},
        )
        if r30 is not None
        else _unavailable("annualized_revenue_usd", "last-30-day revenue × 12", "missing")
    )

    annual_rev = r30 * 12 if r30 is not None else None
    annual_profit = (
        annual_rev * Decimal(str(margin_pct / 100))
        if annual_rev is not None and margin_pct is not None
        else None
    )
    m["annualized_profit_usd"] = (
        MetricResult(
            "annualized_profit_usd",
            float(round(annual_profit, 2)),
            "annualized revenue × (profit margin / 100) — margin is seller-reported",
            {"annual_revenue_usd": float(annual_rev or 0), "margin_pct": margin_pct},
            note="seller-reported margin; verify in diligence",
        )
        if annual_profit is not None
        else _unavailable(
            "annualized_profit_usd",
            "annualized revenue × margin",
            "revenue or margin missing",
        )
    )

    # --- multiples ----------------------------------------------------------------
    m["price_to_annual_revenue"] = _ratio(
        "price_to_annual_revenue",
        "asking price ÷ (last-30-day revenue × 12)",
        price,
        annual_rev,
        {"price_usd": float(price) if price else None},
        places=2,
    )
    m["price_to_annual_profit"] = _ratio(
        "price_to_annual_profit",
        "asking price ÷ annualized profit (seller-reported margin)",
        price,
        annual_profit,
        {"price_usd": float(price) if price else None, "margin_pct": margin_pct},
        places=2,
        note="uses unverified seller margin",
    )
    m["price_to_mrr_months"] = _ratio(
        "price_to_mrr_months",
        "asking price ÷ MRR (months of MRR)",
        price,
        mrr,
        {"price_usd": float(price) if price else None, "mrr_usd": float(mrr) if mrr else None},
        places=1,
    )

    # --- revenue composition --------------------------------------------------------
    m["mrr_share_of_recent_revenue"] = _ratio(
        "mrr_share_of_recent_revenue",
        "MRR ÷ last-30-day revenue",
        mrr,
        r30,
        {"mrr_usd": float(mrr) if mrr else None, "revenue_30d_usd": float(r30) if r30 else None},
    )
    subs = snap.active_subscriptions
    m["avg_revenue_per_subscription_usd"] = _ratio(
        "avg_revenue_per_subscription_usd",
        "MRR ÷ active subscriptions (monthly ARPU proxy)",
        mrr,
        Decimal(subs) if subs else None,
        {"active_subscriptions": subs},
        places=2,
    )
    m["avg_revenue_per_customer_usd"] = _ratio(
        "avg_revenue_per_customer_usd",
        "last-30-day revenue ÷ total customers",
        r30,
        Decimal(snap.customers) if snap.customers else None,
        {"customers": snap.customers},
        places=2,
    )
    m["revenue_per_visitor_usd"] = _ratio(
        "revenue_per_visitor_usd",
        "last-30-day revenue ÷ visitors (30d)",
        r30,
        Decimal(snap.visitors_last_30d) if snap.visitors_last_30d else None,
        {"visitors_last_30d": snap.visitors_last_30d},
    )

    # --- payback ----------------------------------------------------------------------
    m["payback_months_gross"] = _ratio(
        "payback_months_gross",
        "asking price ÷ last-30-day revenue (before any operating costs)",
        price,
        r30,
        {},
        places=1,
        note="pre-cost payback; real payback is longer",
    )
    for pct in MARGIN_LADDER:
        key = f"payback_months_at_{pct}pct_margin"
        denom = r30 * Decimal(pct) / 100 if r30 is not None else None
        m[key] = _ratio(
            key,
            f"asking price ÷ (last-30-day revenue × {pct}%)",
            price,
            denom,
            {"assumed_margin_pct": pct},
            places=1,
            note="modelled scenario, not a guarantee",
        )

    # --- concentration & maturity --------------------------------------------------
    if subs is not None and subs > 0:
        m["customer_concentration_proxy_pct"] = MetricResult(
            "customer_concentration_proxy_pct",
            round(100.0 / subs, 2),
            "100 ÷ active subscriptions (avg MRR share per subscription)",
            {"active_subscriptions": subs},
            note="proxy only; request a real revenue-by-customer breakdown in diligence",
        )
    else:
        m["customer_concentration_proxy_pct"] = _unavailable(
            "customer_concentration_proxy_pct",
            "100 ÷ active subscriptions",
            "active subscriptions missing or zero",
        )

    m["revenue_maturity_ratio"] = _ratio(
        "revenue_maturity_ratio",
        "total lifetime revenue ÷ last-30-day revenue (months of current scale)",
        total,
        r30,
        {"total_usd": float(total) if total else None},
        places=1,
    )
    m["subscription_maturity_proxy"] = _ratio(
        "subscription_maturity_proxy",
        "total lifetime revenue ÷ MRR (lifetime revenue in MRR-months)",
        total,
        mrr,
        {},
        places=1,
    )

    age = business_age_months(snap.founded_date, as_of)
    m["business_age_months"] = (
        MetricResult(
            "business_age_months",
            age,
            "(today − founded date) in months",
            {"founded": str(snap.founded_date)},
            note="founded date is seller-reported",
        )
        if age is not None
        else _unavailable(
            "business_age_months", "(today − founded date)", "founded date missing/invalid"
        )
    )

    # --- history-based metrics ----------------------------------------------------
    hist = history or []
    mrr_series = [h["mrr_cents"] for h in hist if h.get("mrr_cents") is not None]
    rev_series = [
        h["revenue_last_30d_cents"]
        for h in hist
        if h.get("revenue_last_30d_cents") is not None
    ]
    price_series = [
        h["asking_price_cents"] for h in hist if h.get("asking_price_cents") is not None
    ]

    def volatility(key: str, series: list[int], label: str) -> MetricResult:
        if len(series) < 3:
            return _unavailable(
                key,
                f"stdev({label}) ÷ mean({label}) across snapshots",
                f"needs ≥3 snapshots with {label}, have {len(series)}",
            )
        avg = mean(series)
        if avg == 0:
            return _unavailable(key, f"stdev({label}) ÷ mean({label})", "mean is zero")
        return MetricResult(
            key,
            round(pstdev(series) / avg, 4),
            f"population stdev({label}) ÷ mean({label}) (coefficient of variation)",
            {"observations": len(series)},
        )

    m["mrr_volatility"] = volatility("mrr_volatility", mrr_series, "MRR")
    m["revenue_volatility"] = volatility("revenue_volatility", rev_series, "30d revenue")

    if len(mrr_series) >= 3:
        deltas = [b - a for a, b in itertools.pairwise(mrr_series)]
        positive = sum(1 for d in deltas if d >= 0)
        m["growth_consistency"] = MetricResult(
            "growth_consistency",
            round(positive / len(deltas), 2),
            "share of snapshot-over-snapshot MRR changes that are non-negative",
            {"observations": len(deltas)},
        )
    else:
        m["growth_consistency"] = _unavailable(
            "growth_consistency",
            "share of non-negative MRR deltas",
            f"needs ≥3 snapshots, have {len(mrr_series)}",
        )

    price_changes: list[dict[str, Any]] = []
    for a, b in itertools.pairwise(price_series):
        if a != b and a:
            price_changes.append(
                {"from_usd": a / 100, "to_usd": b / 100, "change_pct": round((b - a) / a * 100, 1)}
            )
    m["price_change_history"] = MetricResult(
        "price_change_history",
        float(len(price_changes)),
        "count of asking-price changes across snapshots",
        {"changes": price_changes},
        available=len(price_series) >= 2,
        note=None if len(price_series) >= 2 else "needs ≥2 snapshots with a price",
    )

    # --- forward-looking (explicitly assumption-based) -----------------------------
    if mrr is not None:
        downside = float(mrr) * (1 - bear_monthly_churn) ** 6
        m["estimated_downside_mrr_usd"] = MetricResult(
            "estimated_downside_mrr_usd",
            round(downside, 2),
            f"MRR × (1 − bear churn {bear_monthly_churn:.0%})^6 — six months of bear-case "
            "churn with zero new sales",
            {"mrr_usd": float(mrr), "bear_monthly_churn": bear_monthly_churn},
            note="ASSUMPTION-based scenario, not a forecast",
        )
    else:
        m["estimated_downside_mrr_usd"] = _unavailable(
            "estimated_downside_mrr_usd", "MRR × (1 − bear churn)^6", "MRR missing"
        )

    if r30 is not None:
        breakeven = float(r30) * default_gross_margin * target_payback_months
        m["break_even_price_usd"] = MetricResult(
            "break_even_price_usd",
            round(breakeven, 2),
            f"last-30d revenue × gross margin {default_gross_margin:.0%} × "
            f"{target_payback_months:.0f}-month target payback",
            {
                "revenue_30d_usd": float(r30),
                "gross_margin": default_gross_margin,
                "target_payback_months": target_payback_months,
            },
            note="maximum price under the configured return target; modelled scenario",
        )
    else:
        m["break_even_price_usd"] = _unavailable(
            "break_even_price_usd", "revenue × margin × target payback", "revenue missing"
        )

    return m
