"""Data-quality rules (§26): missing != zero, bounds, cross-field conflicts."""

from __future__ import annotations

from typing import Any

from app.enums import FieldStatus
from app.quality.validation import (
    normalize_startup_payload,
    parse_iso_date,
    regression_warnings,
)
from app.trustmrr.schemas import StartupListItem


def make_item(**overrides: Any) -> StartupListItem:
    payload: dict[str, Any] = {
        "name": "Test",
        "slug": "test",
        "revenue": {"last30Days": 100000, "mrr": 90000, "total": 1200000},
        "onSale": True,
        "askingPrice": 2000000,
    }
    payload.update(overrides)
    return StartupListItem.model_validate(payload)


def test_missing_is_missing_not_zero() -> None:
    nf = normalize_startup_payload(make_item(revenue={"mrr": None}))
    assert nf.values["mrr_cents"] is None
    assert nf.field_status["mrr_cents"] == FieldStatus.MISSING


def test_zero_is_a_real_value() -> None:
    nf = normalize_startup_payload(make_item(revenue={"mrr": 0, "last30Days": 0, "total": 0}))
    assert nf.values["mrr_cents"] == 0
    assert nf.field_status["mrr_cents"] == FieldStatus.VALUE


def test_negative_money_is_invalid_with_warning() -> None:
    nf = normalize_startup_payload(make_item(revenue={"mrr": -500}))
    assert nf.values["mrr_cents"] is None
    assert nf.field_status["mrr_cents"] == FieldStatus.INVALID
    assert any(w["code"] == "out_of_bounds" for w in nf.warnings)


def test_profit_margin_out_of_bounds_invalid() -> None:
    nf = normalize_startup_payload(make_item(profitMarginLast30Days=140))
    assert nf.values["profit_margin_last_30d"] is None
    assert nf.field_status["profit_margin_last_30d"] == FieldStatus.INVALID


def test_profit_margin_is_unverified_when_present() -> None:
    nf = normalize_startup_payload(make_item(profitMarginLast30Days=80))
    assert nf.values["profit_margin_last_30d"] == 80
    assert nf.field_status["profit_margin_last_30d"] == FieldStatus.UNVERIFIED


def test_total_below_recent_revenue_warns() -> None:
    nf = normalize_startup_payload(
        make_item(revenue={"last30Days": 500000, "mrr": 400000, "total": 300000})
    )
    assert any(w["code"] == "revenue_conflict" for w in nf.warnings)


def test_subscriptions_exceeding_customers_warns() -> None:
    nf = normalize_startup_payload(make_item(activeSubscriptions=50, customers=10))
    assert any(w["code"] == "subs_exceed_customers" for w in nf.warnings)


def test_for_sale_without_price_warns() -> None:
    nf = normalize_startup_payload(make_item(askingPrice=None))
    assert any(w["code"] == "missing_asking_price" for w in nf.warnings)


def test_invalid_founded_date_warns_instead_of_crashing() -> None:
    nf = normalize_startup_payload(make_item(foundedDate="not-a-date"))
    assert nf.founded_date is None
    assert any(w["code"] == "invalid_date" for w in nf.warnings)


def test_parse_iso_date_variants() -> None:
    assert parse_iso_date("2023-05-01") == (__import__("datetime").date(2023, 5, 1), False)
    assert parse_iso_date("2023-05-01T10:00:00Z")[0] is not None
    assert parse_iso_date(None) == (None, False)
    assert parse_iso_date("garbage") == (None, True)


def test_refund_fields_marked_not_applicable() -> None:
    nf = normalize_startup_payload(make_item())
    assert nf.field_status["refunds_cents"] == FieldStatus.NOT_APPLICABLE


def test_snapshot_regression_detected() -> None:
    warnings = regression_warnings(
        {"revenue_total_cents": 1000000}, {"revenue_total_cents": 900000}
    )
    assert warnings and warnings[0]["code"] == "snapshot_regression"
    assert regression_warnings(None, {"revenue_total_cents": 900000}) == []
    assert regression_warnings(
        {"revenue_total_cents": 900000}, {"revenue_total_cents": 1000000}
    ) == []
