"""Valuation scenario engine (spec §17).

Bear / base / bull monthly cash-flow projections over 36 months with payback,
cash-on-cash, MOIC, IRR, break-even churn/margin, and a maximum rational price.
Every output is a MODELLED SCENARIO under explicit assumptions — never a
forecast or a guaranteed return, and the rendering layer must say so.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

DISCLAIMER = (
    "Modelled scenarios under explicit assumptions — not forecasts and not "
    "guaranteed returns. Verify every assumption in diligence."
)


@dataclass(frozen=True)
class ScenarioAssumptions:
    name: str
    monthly_churn: float  # fraction of MRR lost per month
    monthly_new_mrr_growth: float  # new MRR added as fraction of current MRR
    gross_margin: float  # after hosting/vendor/support costs
    monthly_fixed_opex_usd: float  # tooling, accounting, misc fixed costs
    payment_processing_rate: float  # Stripe et al.
    monthly_marketing_usd: float = 0.0

    def as_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "monthly_churn": self.monthly_churn,
            "monthly_new_mrr_growth": self.monthly_new_mrr_growth,
            "gross_margin": self.gross_margin,
            "monthly_fixed_opex_usd": self.monthly_fixed_opex_usd,
            "payment_processing_rate": self.payment_processing_rate,
            "monthly_marketing_usd": self.monthly_marketing_usd,
        }


@dataclass
class ScenarioResult:
    assumptions: ScenarioAssumptions
    months: int
    ending_mrr_usd: float
    cumulative_cash_12m: float
    cumulative_cash_24m: float
    cumulative_cash_36m: float
    payback_month: int | None
    cash_on_cash_36m: float | None
    moic_36m: float | None
    irr_annual: float | None
    monthly_cash_flows: list[float] = field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        return {
            "assumptions": self.assumptions.as_json(),
            "months": self.months,
            "ending_mrr_usd": round(self.ending_mrr_usd, 2),
            "cumulative_cash_12m": round(self.cumulative_cash_12m, 2),
            "cumulative_cash_24m": round(self.cumulative_cash_24m, 2),
            "cumulative_cash_36m": round(self.cumulative_cash_36m, 2),
            "payback_month": self.payback_month,
            "cash_on_cash_36m": self.cash_on_cash_36m,
            "moic_36m": self.moic_36m,
            "irr_annual_pct": (
                round(self.irr_annual * 100, 1) if self.irr_annual is not None else None
            ),
            "disclaimer": DISCLAIMER,
        }


def run_scenario(
    mrr_usd: float, price_usd: float, a: ScenarioAssumptions, months: int = 36
) -> ScenarioResult:
    """Project monthly cash flow.

    month m: MRR ← MRR × (1 − churn + growth)
             net revenue = MRR × (1 − processing rate)
             cash = net revenue × gross margin − fixed opex − marketing
    """
    mrr = mrr_usd
    flows: list[float] = []
    cumulative = -price_usd
    payback_month: int | None = None
    cum_12 = cum_24 = cum_36 = -price_usd
    for month in range(1, months + 1):
        mrr = max(0.0, mrr * (1 - a.monthly_churn + a.monthly_new_mrr_growth))
        net_revenue = mrr * (1 - a.payment_processing_rate)
        cash = net_revenue * a.gross_margin - a.monthly_fixed_opex_usd - a.monthly_marketing_usd
        flows.append(round(cash, 2))
        cumulative += cash
        if payback_month is None and cumulative >= 0:
            payback_month = month
        if month == 12:
            cum_12 = cumulative
        if month == 24:
            cum_24 = cumulative
        if month == 36:
            cum_36 = cumulative

    total_inflow = sum(f for f in flows if f > 0)
    moic = round(total_inflow / price_usd, 2) if price_usd > 0 else None
    coc = round(cum_36 / price_usd, 2) if price_usd > 0 else None
    irr = _annual_irr([-price_usd, *flows])
    return ScenarioResult(
        assumptions=a,
        months=months,
        ending_mrr_usd=mrr,
        cumulative_cash_12m=cum_12,
        cumulative_cash_24m=cum_24,
        cumulative_cash_36m=cum_36,
        payback_month=payback_month,
        cash_on_cash_36m=coc,
        moic_36m=moic,
        irr_annual=irr,
        monthly_cash_flows=flows,
    )


def _npv(rate: float, flows: list[float]) -> float:
    return sum(f / (1 + rate) ** i for i, f in enumerate(flows))


def _annual_irr(flows: list[float]) -> float | None:
    """Monthly IRR via bisection, annualized. None when mathematically meaningless."""
    if not flows or flows[0] >= 0 or sum(flows) <= 0:
        return None  # no investment, or the project never returns the capital
    lo, hi = -0.99, 10.0
    if _npv(lo, flows) * _npv(hi, flows) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if _npv(lo, flows) * _npv(mid, flows) <= 0:
            hi = mid
        else:
            lo = mid
    monthly = (lo + hi) / 2
    return (1 + monthly) ** 12 - 1


def break_even_churn(
    mrr_usd: float, price_usd: float, base: ScenarioAssumptions, months: int = 36
) -> float | None:
    """Monthly churn at which 36-month cumulative cash (after price) hits zero."""

    def cash_at(churn: float) -> float:
        trial = ScenarioAssumptions(
            name="breakeven",
            monthly_churn=churn,
            monthly_new_mrr_growth=base.monthly_new_mrr_growth,
            gross_margin=base.gross_margin,
            monthly_fixed_opex_usd=base.monthly_fixed_opex_usd,
            payment_processing_rate=base.payment_processing_rate,
            monthly_marketing_usd=base.monthly_marketing_usd,
        )
        return run_scenario(mrr_usd, price_usd, trial, months).cumulative_cash_36m

    lo, hi = 0.0, 0.6
    if cash_at(lo) < 0:
        return None  # underwater even with zero churn
    if cash_at(hi) > 0:
        return hi  # survives extreme churn
    for _ in range(60):
        mid = (lo + hi) / 2
        if cash_at(mid) > 0:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2, 4)


def break_even_gross_margin(
    mrr_usd: float, price_usd: float, base: ScenarioAssumptions, months: int = 36
) -> float | None:
    """Gross margin at which 36-month cumulative cash (after price) hits zero."""

    def cash_at(margin: float) -> float:
        trial = ScenarioAssumptions(
            name="breakeven",
            monthly_churn=base.monthly_churn,
            monthly_new_mrr_growth=base.monthly_new_mrr_growth,
            gross_margin=margin,
            monthly_fixed_opex_usd=base.monthly_fixed_opex_usd,
            payment_processing_rate=base.payment_processing_rate,
            monthly_marketing_usd=base.monthly_marketing_usd,
        )
        return run_scenario(mrr_usd, price_usd, trial, months).cumulative_cash_36m

    lo, hi = 0.0, 1.0
    if cash_at(hi) < 0:
        return None  # not viable even at 100% margin
    if cash_at(lo) > 0:
        return 0.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if cash_at(mid) < 0:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2, 4)


def max_rational_price(
    mrr_usd: float, base: ScenarioAssumptions, target_payback_months: float, months: int = 36
) -> float:
    """Largest price whose base-case payback is within the target (bisection)."""

    def payback_ok(price: float) -> bool:
        result = run_scenario(mrr_usd, price, base, months)
        return result.payback_month is not None and result.payback_month <= target_payback_months

    lo, hi = 0.0, mrr_usd * 120  # 10 years of MRR as an upper bracket
    if not payback_ok(1.0):
        return 0.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if payback_ok(mid):
            lo = mid
        else:
            hi = mid
    return round(lo, 2)


def build_scenarios(
    mrr_usd: float,
    price_usd: float,
    valuation_config: dict[str, float],
    seller_margin_pct: float | None,
) -> dict[str, Any]:
    """Bear/base/bull scenario set from config; base margin uses the seller's
    reported margin (capped at 90%) when present, else the configured default."""
    cfg = valuation_config
    base_margin = (
        min(seller_margin_pct / 100, 0.90)
        if seller_margin_pct is not None and seller_margin_pct > 0
        else cfg.get("default_gross_margin", 0.80)
    )
    fixed = cfg.get("monthly_fixed_opex_usd", 150.0)
    proc = cfg.get("payment_processing_rate", 0.035)

    def make(name: str, churn_key: str, growth_key: str, margin: float) -> ScenarioAssumptions:
        return ScenarioAssumptions(
            name=name,
            monthly_churn=cfg.get(churn_key, 0.03),
            monthly_new_mrr_growth=cfg.get(growth_key, 0.01),
            gross_margin=margin,
            monthly_fixed_opex_usd=fixed,
            payment_processing_rate=proc,
        )

    bear = make("bear", "bear_monthly_churn", "bear_monthly_new_mrr_growth",
                min(base_margin, cfg.get("bear_gross_margin", 0.65)))
    base = make("base", "base_monthly_churn", "base_monthly_new_mrr_growth", base_margin)
    bull = make("bull", "bull_monthly_churn", "bull_monthly_new_mrr_growth",
                max(base_margin, cfg.get("bull_gross_margin", 0.90)))

    scenarios = {
        name: run_scenario(mrr_usd, price_usd, a).as_json()
        for name, a in (("bear", bear), ("base", base), ("bull", bull))
    }
    target = cfg.get("target_payback_months", 30.0)
    return {
        "inputs": {
            "mrr_usd": mrr_usd,
            "price_usd": price_usd,
            "seller_margin_pct": seller_margin_pct,
            "seller_margin_note": "seller-reported, unverified" if seller_margin_pct else None,
        },
        "scenarios": scenarios,
        "break_even_monthly_churn": break_even_churn(mrr_usd, price_usd, base),
        "break_even_gross_margin": break_even_gross_margin(mrr_usd, price_usd, base),
        "max_rational_price_usd": max_rational_price(mrr_usd, base, target),
        "target_payback_months": target,
        "disclaimer": DISCLAIMER,
    }
