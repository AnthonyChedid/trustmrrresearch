"""Tailored due-diligence checklists (spec §19).

A base checklist covering financial / technical / legal / operational areas,
plus company-specific items generated from red flags and missing data.
"""

from __future__ import annotations

from typing import Any

BASE_CHECKLIST: dict[str, list[str]] = {
    "financial": [
        "Live screen-share of the payment-provider dashboard (Stripe/Paddle/...) — "
        "never rely on screenshots",
        "Monthly MRR bridge for the last 12+ months: new, expansion, contraction, churned MRR",
        "Cohort retention table (monthly cohorts, revenue retention)",
        "Split of monthly vs annual subscriptions and deferred-revenue schedule",
        "Active discounts, coupons, and lifetime deals outstanding",
        "Failed-payment / dunning recovery rates",
        "Refund and chargeback history (12 months)",
        "Revenue by customer — top 10 customers' share of MRR",
        "Affiliate commissions and revenue-share obligations",
        "Paid-advertising spend by channel and attributed revenue",
        "Hosting, vendor, and API costs itemized monthly",
        "Contractor costs and scope",
        "Founder hours per week by activity (labour that must be replaced)",
        "One-time / services revenue mixed into recent totals",
    ],
    "technical": [
        "Read access to all source repositories and full commit history",
        "Deployment access and infrastructure diagram (hosting, DNS, CDN, queues)",
        "Database schema and data volumes",
        "Complete vendor/API dependency list with account ownership and transferability",
        "History of security incidents and current security posture",
        "Backup strategy and a tested restore",
        "Monitoring/alerting coverage",
        "Test coverage and CI/CD pipelines",
        "Secrets management (how keys are stored and rotated at handover)",
        "Outstanding data migrations or schema debt",
        "Manual operating procedures (anything run by hand)",
        "Support backlog and current SLAs",
        "Known technical debt the seller would fix first",
    ],
    "legal": [
        "Entity documents and good standing certificate",
        "Tax filings for the entity (or seller's declaration for unincorporated assets)",
        "Domain ownership and registrar account transfer",
        "Trademark ownership or freedom-to-operate check on the name",
        "Written IP assignment from every contractor who touched the code",
        "Customer-facing terms of service and privacy policy provenance (not copied)",
        "Data-processing agreements and GDPR/consumer-protection posture",
        "Open-source license obligations in the dependency tree",
        "Pending or threatened claims and disputes",
        "Transferability clauses in every critical provider contract",
        "Customer-data transfer requirements (consent needed?)",
        "Payment-provider account transfer eligibility confirmed in writing",
    ],
    "operational": [
        "Founder weekly workload broken down by task",
        "Support ticket volume, channels, and response expectations",
        "Refund-handling process",
        "Sales process: inbound vs outbound, demo requirements",
        "Customer onboarding steps and time-to-value",
        "Content production cadence and who produces it",
        "Community management obligations",
        "Relationships that depend personally on the seller",
        "Written 90-day transition plan",
    ],
}

_FLAG_ITEMS: dict[str, tuple[str, str]] = {
    "T01": ("technical", "Written confirmation of every data source's legality and "
            "licence; assume scraped sources are non-transferable until proven otherwise"),
    "T02": ("technical", "Upstream AI provider terms: usage caps, pricing trajectory, "
            "account transferability, and a costed migration plan to an alternative"),
    "T03": ("technical", "Platform-hosted logic: export path and rebuild cost if the "
            "hosting platform closes the account or changes terms"),
    "F01": ("financial", "Month-by-month revenue since launch — current MRR exceeds "
            "the lifetime evidence; verify the ramp is organic, not prepaid or seeded"),
    "F05": ("financial", "Reconcile MRR vs 30-day revenue: exact split of monthly, "
            "annual, and one-time amounts in the last 90 days"),
    "F07": ("financial", "Identify the customers behind the concentrated subscriptions "
            "and their contract terms/renewal dates"),
    "F08": ("financial", "Annual-prepay schedule: renewal dates, historical annual "
            "renewal rate, deferred-revenue liability at closing"),
    "L01": ("legal", "Resolve brand inconsistency: which entity owns the domain, "
            "trademark, and app accounts under each name"),
    "L02": ("operational", "Traffic/signup attribution split between the seller's "
            "personal audience and transferable channels; test a week without founder "
            "promotion if possible"),
    "L03": ("legal", "Regulatory review in every target market (including UAE/KSA/Qatar) "
            "for licensing requirements in this category"),
    "L04": ("legal", "Data-protection review for sensitive data; confirm customer "
            "consent covers an asset transfer"),
    "M02": ("financial", "Full ad-account access: CAC by channel, payback, and trend — "
            "the business currently buys all of its growth"),
    "M04": ("financial", "Price justification: ask the seller for comparable sales "
            "supporting the premium multiple"),
}

_MISSING_ITEMS: dict[str, tuple[str, str]] = {
    "profit_margin_last_30d": ("financial", "Full cost breakdown — no margin was "
                               "reported; build the P&L from provider dashboards"),
    "active_subscriptions": ("financial", "Subscription count and plan mix export"),
    "customers": ("financial", "Customer count and definition (paying vs free)"),
    "asking_price_cents": ("financial", "Asking price and what assets it includes"),
    "founded_date": ("legal", "Verifiable launch date (domain registration, first "
                     "Stripe charge)"),
}


def build_checklist(
    flag_rule_ids: list[str],
    missing_fields: list[str],
) -> dict[str, Any]:
    checklist = {area: list(items) for area, items in BASE_CHECKLIST.items()}
    specific: list[str] = []
    for rule_id in flag_rule_ids:
        prefix = rule_id.split("_")[0]
        if prefix in _FLAG_ITEMS:
            area, item = _FLAG_ITEMS[prefix]
            if item not in checklist[area]:
                checklist[area].insert(0, item)
                specific.append(item)
    for fld in missing_fields:
        if fld in _MISSING_ITEMS:
            area, item = _MISSING_ITEMS[fld]
            if item not in checklist[area]:
                checklist[area].insert(0, item)
                specific.append(item)
    return {
        "areas": checklist,
        "company_specific_items": specific,
        "total_items": sum(len(v) for v in checklist.values()),
    }
