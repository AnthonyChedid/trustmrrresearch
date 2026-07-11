"""Synchronization service: TrustMRR API -> raw archive -> normalized DB.

Every run:
1. writes each raw response verbatim to ``data/raw/<run-ts>/`` and a
   ``raw_responses`` row (endpoint, params, rate-limit meta, sha256),
2. upserts the *current-state* ``startups`` row,
3. appends an immutable ``financial_snapshots`` row with field statuses and
   validation warnings — history is never overwritten.

Modes: incremental (for-sale universe), full (all startups), dry-run
(fetch+validate, no writes), fixtures (bundled archetypes, no key needed).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.base import utcnow
from app.db.models import FinancialSnapshot, RawResponse, Startup, SyncRun
from app.enums import RunStatus, SaleStatus, SyncMode
from app.logging_setup import get_logger
from app.quality.validation import (
    NormalizedFinancials,
    normalize_startup_payload,
    regression_warnings,
)
from app.trustmrr.client import ApiResponse, StartupSource, TrustMRRError
from app.trustmrr.schemas import (
    StartupDetail,
    StartupListItem,
    StartupListResponse,
    parse_detail_body,
)

log = get_logger(__name__)

PUBLIC_LISTING_URL = "https://trustmrr.com/{slug}"


@dataclass
class SyncReport:
    run_id: int | None
    mode: str
    dry_run: bool
    pages_fetched: int = 0
    startups_seen: int = 0
    startups_created: int = 0
    startups_updated: int = 0
    details_fetched: int = 0
    snapshots_written: int = 0
    warnings: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)


class SyncService:
    def __init__(
        self,
        session: Session,
        source: StartupSource,
        settings: Settings | None = None,
    ) -> None:
        self._session = session
        self._source = source
        self._settings = settings or get_settings()

    # -- raw preservation ------------------------------------------------------

    def _archive_response(
        self,
        run: SyncRun | None,
        response: ApiResponse,
        raw_dir: Path | None,
        seq: int,
    ) -> RawResponse | None:
        if run is None:
            return None
        body_bytes = json.dumps(response.body, sort_keys=True).encode("utf-8")
        sha = hashlib.sha256(body_bytes).hexdigest()
        file_path: str | None = None
        if raw_dir is not None:
            safe_name = response.endpoint.strip("/").replace("/", "_") or "root"
            target = raw_dir / f"{seq:04d}_{safe_name}.json"
            target.write_text(
                json.dumps(
                    {
                        "endpoint": response.endpoint,
                        "params": response.params,
                        "status_code": response.status_code,
                        "retrieved_at": response.retrieved_at.isoformat(),
                        "rate_limit": response.rate_limit,
                        "body": response.body,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            file_path = str(target)
        raw = RawResponse(
            sync_run=run,
            endpoint=response.endpoint,
            params=response.params,
            status_code=response.status_code,
            retrieved_at=response.retrieved_at,
            rate_limit_meta=response.rate_limit,
            body=response.body,
            file_path=file_path,
            body_sha256=sha,
        )
        self._session.add(raw)
        self._session.flush()
        return raw

    # -- normalization ----------------------------------------------------------

    def _upsert_startup(
        self,
        item: StartupListItem | StartupDetail,
        nf: NormalizedFinancials,
        report: SyncReport,
        is_detail: bool,
    ) -> Startup:
        startup = self._session.scalar(select(Startup).where(Startup.slug == item.slug))
        created = startup is None
        if startup is None:
            startup = Startup(slug=item.slug, name=item.name)
            self._session.add(startup)

        startup.name = item.name
        startup.description = item.description
        startup.icon_url = item.icon
        startup.website = item.website
        startup.country = item.country
        startup.category = item.category
        startup.target_audience = item.target_audience
        startup.founded_date = nf.founded_date
        startup.x_handle = item.x_handle
        startup.payment_provider = item.payment_provider
        startup.trustmrr_rank = item.rank
        startup.asking_price_cents = nf.values.get("asking_price_cents")
        startup.first_listed_for_sale_at = nf.first_listed_at
        startup.listing_url = PUBLIC_LISTING_URL.format(slug=item.slug)
        if item.on_sale is True:
            startup.sale_status = SaleStatus.FOR_SALE
        elif item.on_sale is False:
            startup.sale_status = SaleStatus.NOT_FOR_SALE
        else:
            startup.sale_status = SaleStatus.UNKNOWN
        startup.last_synced_at = utcnow()

        if is_detail and isinstance(item, StartupDetail):
            startup.x_follower_count = item.x_follower_count
            startup.is_merchant_of_record = item.is_merchant_of_record
            startup.founder_message = item.founder_message
            startup.domain_rating = item.domain_rating
            startup.tech_stack = [t.model_dump() for t in item.tech_stack]
            startup.marketing_channels = [m.model_dump() for m in item.marketing_channels]
            startup.cofounders = [c.model_dump() for c in item.cofounders]
            startup.startup_insights = (
                item.startup_insights.model_dump() if item.startup_insights else {}
            )
            startup.details_synced_at = utcnow()

        self._session.flush()
        if created:
            report.startups_created += 1
        else:
            report.startups_updated += 1
        return startup

    def _latest_snapshot_values(self, startup: Startup) -> dict[str, Any] | None:
        snap = self._session.scalar(
            select(FinancialSnapshot)
            .where(FinancialSnapshot.startup_id == startup.id)
            .order_by(FinancialSnapshot.captured_at.desc(), FinancialSnapshot.id.desc())
            .limit(1)
        )
        if snap is None:
            return None
        return {"revenue_total_cents": snap.revenue_total_cents}

    def _append_snapshot(
        self,
        startup: Startup,
        nf: NormalizedFinancials,
        run: SyncRun | None,
        raw: RawResponse | None,
        endpoint: str,
        report: SyncReport,
    ) -> FinancialSnapshot:
        warnings = list(nf.warnings)
        warnings.extend(regression_warnings(self._latest_snapshot_values(startup), nf.values))
        snapshot = FinancialSnapshot(
            startup_id=startup.id,
            sync_run_id=run.id if run else None,
            raw_response_id=raw.id if raw else None,
            source_endpoint=endpoint,
            currency="USD",
            field_status=dict(nf.field_status),
            validation_warnings=warnings,
            **nf.values,
        )
        self._session.add(snapshot)
        report.snapshots_written += 1
        report.warnings += len(warnings)
        return snapshot

    # -- main entry point --------------------------------------------------------

    def run(
        self,
        mode: SyncMode = SyncMode.INCREMENTAL,
        include_details: bool = True,
        dry_run: bool = False,
        max_startups: int | None = None,
    ) -> SyncReport:
        if max_startups is not None and max_startups < 1:
            raise ValueError("max_startups must be at least 1")

        run: SyncRun | None = None
        raw_dir: Path | None = None
        if not dry_run:
            run = SyncRun(mode=mode, status=RunStatus.RUNNING)
            self._session.add(run)
            self._session.flush()
            raw_dir = (
                self._settings.raw_snapshot_dir
                / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            )
            raw_dir.mkdir(parents=True, exist_ok=True)

        report = SyncReport(run_id=run.id if run else None, mode=mode, dry_run=dry_run)
        on_sale_filter = None if mode == SyncMode.FULL else True
        seq = 0
        seen_slugs: list[str] = []

        for page_response in self._source.iter_startup_pages(on_sale=on_sale_filter):
            seq += 1
            report.pages_fetched += 1
            raw = None if dry_run else self._archive_response(run, page_response, raw_dir, seq)
            try:
                parsed = StartupListResponse.model_validate(page_response.body)
            except ValidationError as exc:
                report.errors.append(
                    {"where": page_response.endpoint, "error": f"schema validation: {exc}"}
                )
                log.warning("list_page_schema_invalid", endpoint=page_response.endpoint)
                continue
            for item in parsed.data:
                if max_startups is not None and report.startups_seen >= max_startups:
                    break
                report.startups_seen += 1
                seen_slugs.append(item.slug)
                if dry_run:
                    normalize_startup_payload(item)  # validate, no writes
                    continue
                nf = normalize_startup_payload(item)
                startup = self._upsert_startup(item, nf, report, is_detail=False)
                if not include_details:
                    self._append_snapshot(
                        startup, nf, run, raw, page_response.endpoint, report
                    )
            if max_startups is not None and report.startups_seen >= max_startups:
                break

        if include_details:
            for slug in seen_slugs:
                try:
                    detail_response = self._source.get_startup(slug)
                except TrustMRRError as exc:
                    report.errors.append({"where": f"/startups/{slug}", "error": str(exc)})
                    log.warning("detail_fetch_failed", slug=slug, error=str(exc))
                    continue
                seq += 1
                report.details_fetched += 1
                if dry_run:
                    continue
                raw = self._archive_response(run, detail_response, raw_dir, seq)
                try:
                    detail = parse_detail_body(detail_response.body)
                except ValidationError as exc:
                    report.errors.append(
                        {"where": f"/startups/{slug}", "error": f"schema validation: {exc}"}
                    )
                    continue
                nf = normalize_startup_payload(detail)
                startup = self._upsert_startup(detail, nf, report, is_detail=True)
                self._append_snapshot(
                    startup, nf, run, raw, detail_response.endpoint, report
                )

        if run is not None:
            run.pages_fetched = report.pages_fetched
            run.startups_seen = report.startups_seen
            run.startups_created = report.startups_created
            run.startups_updated = report.startups_updated
            run.details_fetched = report.details_fetched
            run.errors = report.errors
            run.status = RunStatus.PARTIAL if report.errors else RunStatus.COMPLETED
            run.finished_at = utcnow()
            self._session.flush()
        return report
