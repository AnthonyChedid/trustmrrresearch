"""Data-quality rules (spec §26).

Missing values stay ``None`` and are labelled with an explicit
:class:`~app.enums.FieldStatus`; they are never coerced to zero. Implausible
values are nulled out, labelled ``INVALID`` and reported as warnings rather
than silently accepted or dropped.

Note on trust levels: TrustMRR verifies *revenue* via payment-provider
integration, so revenue fields are platform-verified. ``profitMarginLast30Days``
and ``foundedDate`` are seller inputs → labelled ``UNVERIFIED`` even when
present. This distinction feeds the fact-typing layer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from app.enums import FieldStatus
from app.trustmrr.schemas import StartupDetail, StartupListItem

# Fields verified by TrustMRR through the payment provider.
_VERIFIED_MONEY_FIELDS = ("mrr_cents", "revenue_last_30d_cents", "revenue_total_cents")
# Seller-provided fields that are shown but not independently verified.
_SELLER_NUMERIC_FIELDS = ("profit_margin_last_30d",)

MAX_PLAUSIBLE_GROWTH = 100.0  # 10,000% in decimal form
MAX_PLAUSIBLE_MULTIPLE = 1000.0


@dataclass
class NormalizedFinancials:
    """Snapshot-ready values + per-field status + validation warnings."""

    values: dict[str, Any] = field(default_factory=dict)
    field_status: dict[str, str] = field(default_factory=dict)
    warnings: list[dict[str, str]] = field(default_factory=list)
    founded_date: date | None = None
    first_listed_at: datetime | None = None

    def warn(self, code: str, message: str, fld: str | None = None) -> None:
        entry = {"code": code, "message": message}
        if fld:
            entry["field"] = fld
        self.warnings.append(entry)


def parse_iso_date(raw: str | None) -> tuple[date | None, bool]:
    """Return (value, is_invalid). ``None`` input is simply missing."""
    if raw is None or raw == "":
        return None, False
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date(), False
    except ValueError:
        try:
            return date.fromisoformat(raw[:10]), False
        except ValueError:
            return None, True


def parse_iso_datetime(raw: str | None) -> tuple[datetime | None, bool]:
    if raw is None or raw == "":
        return None, False
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed, False
    except ValueError:
        return None, True


def _set_numeric(
    nf: NormalizedFinancials,
    fld: str,
    value: float | int | None,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
    unverified: bool = False,
) -> None:
    if value is None:
        nf.values[fld] = None
        nf.field_status[fld] = FieldStatus.MISSING
        return
    if (minimum is not None and value < minimum) or (
        maximum is not None and value > maximum
    ):
        nf.values[fld] = None
        nf.field_status[fld] = FieldStatus.INVALID
        nf.warn(
            "out_of_bounds",
            f"{fld}={value} outside plausible range "
            f"[{minimum if minimum is not None else '-inf'}, "
            f"{maximum if maximum is not None else 'inf'}]; treated as invalid",
            fld,
        )
        return
    nf.values[fld] = value
    nf.field_status[fld] = FieldStatus.UNVERIFIED if unverified else FieldStatus.VALUE


def normalize_startup_payload(item: StartupListItem | StartupDetail) -> NormalizedFinancials:
    """Validate one API payload into snapshot-ready values + statuses + warnings."""
    nf = NormalizedFinancials()
    revenue = item.revenue

    _set_numeric(nf, "mrr_cents", revenue.mrr if revenue else None, minimum=0)
    _set_numeric(
        nf, "revenue_last_30d_cents", revenue.last_30_days if revenue else None, minimum=0
    )
    _set_numeric(nf, "revenue_total_cents", revenue.total if revenue else None, minimum=0)
    _set_numeric(nf, "asking_price_cents", item.asking_price, minimum=0)
    _set_numeric(
        nf,
        "profit_margin_last_30d",
        item.profit_margin_last_30_days,
        minimum=-100,
        maximum=100,
        unverified=True,
    )
    _set_numeric(
        nf, "growth_30d", item.growth_30d, minimum=-1.0, maximum=MAX_PLAUSIBLE_GROWTH
    )
    _set_numeric(
        nf, "growth_mrr_30d", item.growth_mrr_30d, minimum=-1.0, maximum=MAX_PLAUSIBLE_GROWTH
    )
    _set_numeric(nf, "multiple", item.multiple, minimum=0, maximum=MAX_PLAUSIBLE_MULTIPLE)
    _set_numeric(nf, "active_subscriptions", item.active_subscriptions, minimum=0)
    _set_numeric(nf, "customers", item.customers, minimum=0)
    _set_numeric(nf, "visitors_last_30d", item.visitors_last_30_days, minimum=0)
    _set_numeric(
        nf,
        "search_impressions_last_30d",
        item.google_search_impressions_last_30_days,
        minimum=0,
    )
    _set_numeric(nf, "revenue_per_visitor", item.revenue_per_visitor, minimum=0)
    _set_numeric(nf, "trustmrr_rank", item.rank, minimum=0)
    nf.values["on_sale"] = item.on_sale
    nf.field_status["on_sale"] = (
        FieldStatus.VALUE if item.on_sale is not None else FieldStatus.MISSING
    )

    # Refunds/chargebacks are not provided by this API version.
    for fld in ("refunds_cents", "chargebacks_cents"):
        nf.values[fld] = None
        nf.field_status[fld] = FieldStatus.NOT_APPLICABLE

    # --- dates ---------------------------------------------------------------
    founded, invalid = parse_iso_date(item.founded_date)
    if invalid:
        nf.warn("invalid_date", f"foundedDate {item.founded_date!r} is not ISO", "founded_date")
    nf.founded_date = founded

    listed, invalid = parse_iso_datetime(item.first_listed_for_sale_at)
    if invalid:
        nf.warn(
            "invalid_date",
            f"firstListedForSaleAt {item.first_listed_for_sale_at!r} is not ISO",
            "first_listed_at",
        )
    nf.first_listed_at = listed

    # --- cross-field consistency (§26) ----------------------------------------
    mrr = nf.values.get("mrr_cents")
    r30 = nf.values.get("revenue_last_30d_cents")
    total = nf.values.get("revenue_total_cents")
    subs = nf.values.get("active_subscriptions")
    customers = nf.values.get("customers")

    if total is not None and r30 is not None and total < r30:
        nf.warn(
            "revenue_conflict",
            f"total lifetime revenue ({total}c) is lower than last-30-day revenue "
            f"({r30}c) — likely a data error or a very new product",
        )
    if total is not None and mrr is not None and mrr > 0 and total < mrr:
        nf.warn(
            "revenue_conflict",
            f"total lifetime revenue ({total}c) is below current MRR ({mrr}c)",
        )
    if (
        subs is not None
        and customers is not None
        and subs > customers
    ):
        nf.warn(
            "subs_exceed_customers",
            f"activeSubscriptions ({subs}) exceeds total customers ({customers})",
        )
    if item.on_sale and nf.values.get("asking_price_cents") is None:
        nf.warn(
            "missing_asking_price",
            "listed for sale but no asking price — excluded from budget-tier rankings",
            "asking_price_cents",
        )
    if mrr is not None and r30 is not None and r30 == 0 and mrr > 0:
        nf.warn(
            "revenue_conflict",
            "MRR is positive but last-30-day revenue is zero",
        )
    return nf


def regression_warnings(
    previous: dict[str, Any] | None, current: dict[str, Any]
) -> list[dict[str, str]]:
    """Detect metrics that moved backwards in ways that need explanation (§26).

    Total lifetime revenue is monotonically non-decreasing by definition, so a
    drop signals a data problem (refund restatement or provider change).
    """
    warnings: list[dict[str, str]] = []
    if not previous:
        return warnings
    prev_total = previous.get("revenue_total_cents")
    cur_total = current.get("revenue_total_cents")
    if prev_total is not None and cur_total is not None and cur_total < prev_total:
        warnings.append(
            {
                "code": "snapshot_regression",
                "message": (
                    f"total revenue moved backwards ({prev_total}c -> {cur_total}c) "
                    "between snapshots"
                ),
                "field": "revenue_total_cents",
            }
        )
    return warnings
