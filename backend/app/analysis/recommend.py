"""Recommendation engine (spec §16): Buy / Investigate / Watch / Reject.

Deterministic rules over (overall score, confidence, red flags, valuation).
Every verdict carries human-readable reasons and the concrete evidence that
would change it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.analysis.red_flags import Flag
from app.enums import Recommendation, Severity


@dataclass
class Verdict:
    recommendation: Recommendation
    reasons: list[str] = field(default_factory=list)
    change_conditions: list[str] = field(default_factory=list)


def decide(
    overall: float,
    confidence: float,
    flags: list[Flag],
    *,
    price_present: bool,
    revenue_multiple: float | None,
    thresholds: dict[str, float],
) -> Verdict:
    buy_min = thresholds.get("buy_min_overall", 70)
    buy_conf = thresholds.get("buy_min_confidence", 55)
    watch_min = thresholds.get("watch_min_overall", 40)
    reject_below = thresholds.get("reject_below_overall", 40)
    max_multiple = thresholds.get("max_reasonable_revenue_multiple", 6.0)

    criticals = [f for f in flags if f.severity == Severity.CRITICAL]
    highs = [f for f in flags if f.severity == Severity.HIGH]
    reasons: list[str] = []
    conditions: list[str] = []

    # --- Reject ---------------------------------------------------------------
    if len(criticals) >= 2:
        reasons.append(
            f"{len(criticals)} critical red flags: "
            + "; ".join(f.rule_id for f in criticals)
        )
        conditions.append(
            "Reject → Investigate only if every critical flag is conclusively "
            "disproven with primary evidence."
        )
        return Verdict(Recommendation.REJECT, reasons, conditions)

    if overall < reject_below:
        reasons.append(f"overall score {overall:.0f} below reject threshold {reject_below:.0f}")
        conditions.append(
            f"Reject → Watch if a future snapshot lifts the overall score above "
            f"{watch_min:.0f} (e.g. improved margin or growth data)."
        )
        return Verdict(Recommendation.REJECT, reasons, conditions)

    if revenue_multiple is not None and revenue_multiple > max_multiple:
        reasons.append(
            f"asking {revenue_multiple:.1f}× annualized revenue exceeds the configured "
            f"maximum of {max_multiple:.1f}×"
        )
        conditions.append(
            f"Reject → Investigate if the asking price drops below "
            f"{max_multiple:.1f}× annualized revenue or verified growth justifies a premium."
        )
        return Verdict(Recommendation.REJECT, reasons, conditions)

    # --- one critical flag caps at Investigate ---------------------------------
    if criticals:
        flag = criticals[0]
        reasons.append(f"critical red flag {flag.rule_id}: {flag.message}")
        conditions.append(
            f"Investigate → Buy only if {flag.rule_id} is disproven with primary "
            "evidence (and the Buy criteria below are met)."
        )
        if overall >= watch_min:
            return Verdict(Recommendation.INVESTIGATE, reasons, conditions)
        return Verdict(Recommendation.REJECT, [*reasons, "score also below Watch band"], conditions)

    # --- Buy ---------------------------------------------------------------------
    if overall >= buy_min and confidence >= buy_conf and price_present and len(highs) <= 1:
        reasons.append(
            f"overall {overall:.0f} ≥ {buy_min:.0f}, confidence {confidence:.0f} ≥ "
            f"{buy_conf:.0f}, no critical flags"
        )
        if highs:
            reasons.append(f"one high-severity flag to resolve in diligence: {highs[0].rule_id}")
        conditions.append(
            "Buy is conditional on diligence: verified payment-provider transfer, "
            "verified cost structure, and signed IP assignment (see checklist)."
        )
        return Verdict(Recommendation.BUY, reasons, conditions)

    # --- Investigate ----------------------------------------------------------------
    if overall >= buy_min - 10:
        if confidence < buy_conf:
            reasons.append(
                f"attractive score {overall:.0f} but confidence {confidence:.0f} < "
                f"{buy_conf:.0f} — evidence is too thin to buy"
            )
            conditions.append(
                f"Investigate → Buy if research confidence rises above {buy_conf:.0f} "
                "(independent sources, verified costs, more snapshot history) while the "
                f"overall score stays ≥ {buy_min:.0f}."
            )
        if not price_present:
            reasons.append("no asking price — request one from the seller")
            conditions.append("Investigate → Buy once a price is listed and the multiple is sane.")
        if len(highs) > 1:
            reasons.append(
                "multiple high-severity flags: " + "; ".join(f.rule_id for f in highs)
            )
            conditions.append(
                "Investigate → Buy if the high-severity flags are resolved in diligence."
            )
        if not reasons:
            reasons.append(f"score {overall:.0f} just below the Buy bar {buy_min:.0f}")
            conditions.append(
                f"Investigate → Buy if the next snapshot lifts the score above {buy_min:.0f}."
            )
        return Verdict(Recommendation.INVESTIGATE, reasons, conditions)

    # --- Watch ------------------------------------------------------------------------
    reasons.append(
        f"overall {overall:.0f} in the Watch band [{watch_min:.0f}, {buy_min - 10:.0f})"
    )
    conditions.append(
        "Watch → Investigate if MRR holds or grows across 3+ snapshots, or the price "
        "drops enough to improve valuation attractiveness."
    )
    return Verdict(Recommendation.WATCH, reasons, conditions)
