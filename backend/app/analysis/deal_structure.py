"""Deal-structure recommendations (spec §18).

Deterministic rules over price, MRR, and red flags. Output is a negotiation
starting point, explicitly NOT legal advice.
"""

from __future__ import annotations

from typing import Any

LEGAL_DISCLAIMER = (
    "This structure is an analytical starting point for negotiation. It is not "
    "legal advice and is not a substitute for qualified legal counsel in the "
    "relevant jurisdictions."
)


def recommend_deal_structure(
    price_usd: float | None,
    mrr_usd: float | None,
    flag_rule_ids: list[str],
    payment_provider: str | None,
) -> dict[str, Any]:
    if price_usd is None or price_usd <= 0:
        return {
            "available": False,
            "reason": "no asking price — request one before structuring an offer",
            "disclaimer": LEGAL_DISCLAIMER,
        }

    criticals_or_provider_risk = any(
        r.startswith(("T01", "T02", "T03", "T04", "F01")) for r in flag_rule_ids
    )
    brand_risk = any(r.startswith("L02") for r in flag_rule_ids)
    prepay_risk = any(r.startswith(("F08", "F05")) for r in flag_rule_ids)

    # More perceived risk -> less cash at closing, more contingent consideration.
    upfront_pct = 0.70
    if criticals_or_provider_risk:
        upfront_pct -= 0.15
    if brand_risk:
        upfront_pct -= 0.10
    if prepay_risk:
        upfront_pct -= 0.05
    upfront_pct = max(upfront_pct, 0.40)

    holdback_pct = 0.10
    remaining_pct = round(1 - upfront_pct - holdback_pct, 4)
    milestone_1_pct = round(remaining_pct / 2, 4)
    milestone_2_pct = round(remaining_pct - milestone_1_pct, 4)

    retained_mrr_target = round(mrr_usd * 0.85, 0) if mrr_usd else None
    components: list[dict[str, Any]] = [
        {
            "type": "cash_at_closing",
            "amount_usd": round(price_usd * upfront_pct, 0),
            "pct": upfront_pct,
            "detail": "paid at closing after asset transfer confirmations",
        },
        {
            "type": "mrr_retention_milestone",
            "amount_usd": round(price_usd * milestone_1_pct, 0),
            "pct": milestone_1_pct,
            "detail": (
                f"payable after 60 days if retained MRR stays at or above "
                f"${retained_mrr_target:,.0f} (85% of closing MRR)"
                if retained_mrr_target
                else "payable after 60 days if retained MRR stays at or above 85% of "
                "closing MRR (level to be verified in diligence)"
            ),
        },
        {
            "type": "provider_transfer_milestone",
            "amount_usd": round(price_usd * milestone_2_pct, 0),
            "pct": milestone_2_pct,
            "detail": (
                f"payable after 90 days if {payment_provider or 'the payment provider'} "
                "and all critical vendor accounts are fully transferred and active"
            ),
        },
        {
            "type": "holdback",
            "amount_usd": round(price_usd * holdback_pct, 0),
            "pct": holdback_pct,
            "detail": "held in escrow 120 days for refunds, chargebacks, and "
            "undisclosed liabilities",
        },
        {
            "type": "transition_support",
            "detail": "45 days of seller transition support (documented handover, "
            "intro to key vendors/customers), extended to 60 days if brand-dependency "
            "risk is confirmed" if brand_risk else "45 days of seller transition support",
        },
        {"type": "non_compete", "detail": "24-month non-compete in the product's niche"},
        {"type": "non_solicitation", "detail": "24-month customer/contractor non-solicitation"},
        {
            "type": "reps_and_warranties",
            "detail": "standard reps: revenue accuracy, IP ownership, contractor IP "
            "assignments, no undisclosed disputes, data-protection compliance",
        },
    ]
    return {
        "available": True,
        "price_usd": price_usd,
        "components": components,
        "rationale": {
            "upfront_pct": upfront_pct,
            "risk_drivers": {
                "provider_or_dependency_risk": criticals_or_provider_risk,
                "founder_brand_risk": brand_risk,
                "prepay_or_revenue_mix_risk": prepay_risk,
            },
        },
        "disclaimer": LEGAL_DISCLAIMER,
    }


def render_structure_text(structure: dict[str, Any]) -> str:
    if not structure.get("available"):
        return f"No structure recommended: {structure.get('reason')}"
    lines = ["Recommended structure", ""]
    for c in structure["components"]:
        amount = f"${c['amount_usd']:,.0f} — " if c.get("amount_usd") else ""
        lines.append(f"- {amount}{c['detail']}")
    lines += ["", structure["disclaimer"]]
    return "\n".join(lines)
