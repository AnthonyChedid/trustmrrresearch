"""Sync service tests: snapshots, raw preservation, incremental behaviour."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import FinancialSnapshot, RawResponse, Startup, SyncRun
from app.enums import FieldStatus, SaleStatus, SyncMode
from app.trustmrr.fixtures import FixtureClient
from app.trustmrr.sync import SyncService
from app.trustmrr.timeline import compute_timeline
from tests.conftest import FIXTURES_DIR


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        RAW_SNAPSHOT_DIRECTORY=str(tmp_path / "raw"),
        REPORT_DIRECTORY=str(tmp_path / "reports"),
    )


@pytest.fixture()
def service(db: Session, settings: Settings) -> SyncService:
    client = FixtureClient(FIXTURES_DIR / "trustmrr")
    return SyncService(db, client, settings)


def test_fixture_sync_creates_startups_and_snapshots(service: SyncService, db: Session) -> None:
    report = service.run(mode=SyncMode.FIXTURES, include_details=True)
    db.commit()

    startups = db.scalars(select(Startup)).all()
    assert len(startups) == 13
    assert report.startups_created == 13
    assert report.snapshots_written == 13
    assert report.pages_fetched == 2  # 13 items at API max page size 10

    flow = db.scalar(select(Startup).where(Startup.slug == "flowmetric"))
    assert flow is not None
    assert flow.sale_status == SaleStatus.FOR_SALE
    assert flow.asking_price_cents == 26000000
    assert flow.payment_provider == "stripe"
    assert flow.tech_stack and flow.tech_stack[0]["slug"] == "nextjs"
    assert flow.founder_message is not None
    snap = flow.snapshots[-1]
    assert snap.mrr_cents == 820000
    assert snap.currency == "USD"
    assert snap.field_status["mrr_cents"] == FieldStatus.VALUE
    # Profit margin is seller-reported, not platform-verified.
    assert snap.field_status["profit_margin_last_30d"] == FieldStatus.UNVERIFIED


def test_sync_limit_stops_after_requested_number(
    service: SyncService, db: Session
) -> None:
    report = service.run(
        mode=SyncMode.FIXTURES,
        include_details=False,
        max_startups=5,
    )
    db.commit()

    assert report.startups_seen == 5
    assert report.startups_created == 5
    assert report.pages_fetched == 1
    assert report.snapshots_written == 5
    assert len(db.scalars(select(Startup)).all()) == 5


def test_sync_limit_must_be_positive(service: SyncService) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        service.run(max_startups=0)


def test_missing_fields_are_missing_not_zero(service: SyncService, db: Session) -> None:
    service.run(mode=SyncMode.FIXTURES)
    db.commit()
    ghost = db.scalar(select(Startup).where(Startup.slug == "ghostmetrics"))
    assert ghost is not None
    snap = ghost.snapshots[-1]
    assert snap.asking_price_cents is None
    assert snap.field_status["asking_price_cents"] == FieldStatus.MISSING
    assert snap.field_status["customers"] == FieldStatus.MISSING
    codes = {w["code"] for w in snap.validation_warnings}
    assert "missing_asking_price" in codes


def test_raw_responses_preserved_on_disk_and_db(
    service: SyncService, db: Session, settings: Settings
) -> None:
    service.run(mode=SyncMode.FIXTURES)
    db.commit()
    raws = db.scalars(select(RawResponse)).all()
    # 2 list pages + 13 details
    assert len(raws) == 15
    assert all(r.body_sha256 for r in raws)
    files = list(settings.raw_snapshot_dir.rglob("*.json"))
    assert len(files) == 15
    assert all(r.file_path and Path(r.file_path).exists() for r in raws)


def test_second_sync_appends_snapshots_never_overwrites(
    service: SyncService, db: Session
) -> None:
    service.run(mode=SyncMode.FIXTURES)
    db.commit()
    first = db.scalars(select(FinancialSnapshot)).all()
    service.run(mode=SyncMode.FIXTURES)
    db.commit()
    second = db.scalars(select(FinancialSnapshot)).all()
    assert len(second) == 2 * len(first)
    startups = db.scalars(select(Startup)).all()
    assert len(startups) == 13  # upsert, no duplicates


def test_dry_run_writes_nothing(db: Session, settings: Settings) -> None:
    client = FixtureClient(FIXTURES_DIR / "trustmrr")
    service = SyncService(db, client, settings)
    report = service.run(mode=SyncMode.DRY_RUN, dry_run=True)
    db.commit()
    assert report.startups_seen == 13
    assert db.scalars(select(Startup)).all() == []
    assert db.scalars(select(SyncRun)).all() == []
    assert not settings.raw_snapshot_dir.exists() or not list(
        settings.raw_snapshot_dir.rglob("*.json")
    )


def test_timeline_detects_changes_between_snapshots(
    service: SyncService, db: Session
) -> None:
    service.run(mode=SyncMode.FIXTURES)
    db.commit()
    flow = db.scalar(select(Startup).where(Startup.slug == "flowmetric"))
    assert flow is not None
    # Simulate the next sync observing a price drop + MRR move.
    old = flow.snapshots[-1]
    db.add(
        FinancialSnapshot(
            startup_id=flow.id,
            mrr_cents=(old.mrr_cents or 0) + 15000,
            revenue_last_30d_cents=old.revenue_last_30d_cents,
            revenue_total_cents=old.revenue_total_cents,
            asking_price_cents=24000000,
            on_sale=True,
        )
    )
    db.commit()
    db.refresh(flow)
    events = compute_timeline(list(flow.snapshots))
    changed = {e.field for e in events}
    assert "asking_price_cents" in changed
    assert "mrr_cents" in changed


def test_detail_failure_is_recorded_not_fatal(db: Session, settings: Settings) -> None:
    client = FixtureClient(FIXTURES_DIR / "trustmrr")
    original = client.get_startup

    def flaky(slug: str):  # type: ignore[no-untyped-def]
        if slug == "quicknotes":
            from app.trustmrr.client import TrustMRRServerError

            raise TrustMRRServerError("boom")
        return original(slug)

    client.get_startup = flaky  # type: ignore[method-assign]
    service = SyncService(db, client, settings)
    report = service.run(mode=SyncMode.FIXTURES)
    db.commit()
    assert len(report.errors) == 1
    assert report.errors[0]["where"] == "/startups/quicknotes"
    assert report.details_fetched == 12
    run = db.scalars(select(SyncRun)).one()
    assert run.status == "partial"
