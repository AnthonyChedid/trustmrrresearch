"""Change tracking across historical snapshots (spec §5)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from typing import Any

from app.db.models import FinancialSnapshot

TRACKED_FIELDS: tuple[tuple[str, str], ...] = (
    ("mrr_cents", "MRR"),
    ("revenue_last_30d_cents", "30-day revenue"),
    ("revenue_total_cents", "Total revenue"),
    ("asking_price_cents", "Asking price"),
    ("active_subscriptions", "Active subscriptions"),
    ("customers", "Customers"),
    ("visitors_last_30d", "Visitors (30d)"),
    ("growth_30d", "Revenue growth (30d)"),
    ("growth_mrr_30d", "MRR growth (30d)"),
    ("profit_margin_last_30d", "Profit margin"),
    ("on_sale", "Sale status"),
)


@dataclass(frozen=True)
class ChangeEvent:
    field: str
    label: str
    old: Any
    new: Any
    from_ts: datetime
    to_ts: datetime


def compute_timeline(snapshots: list[FinancialSnapshot]) -> list[ChangeEvent]:
    """Diff consecutive snapshots (oldest -> newest) over the tracked fields."""
    ordered = sorted(snapshots, key=lambda s: (s.captured_at, s.id))
    events: list[ChangeEvent] = []
    for prev, cur in pairwise(ordered):
        for fld, label in TRACKED_FIELDS:
            old, new = getattr(prev, fld), getattr(cur, fld)
            if old != new:
                events.append(
                    ChangeEvent(
                        field=fld,
                        label=label,
                        old=old,
                        new=new,
                        from_ts=prev.captured_at,
                        to_ts=cur.captured_at,
                    )
                )
    return events
