"""``trustmrr`` command-line interface (Typer)."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from app.enums import SyncMode
from app.logging_setup import configure_logging

cli = typer.Typer(
    name="trustmrr",
    help="TrustMRR Deal Screener — sync, screen, research, and report.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,  # never dump locals (could contain data)
)
console = Console()

DEFAULT_FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "trustmrr"


def _ensure_schema() -> None:
    """Create tables if the DB is empty (Alembic remains the source of truth)."""
    from app.db import models  # noqa: F401
    from app.db.base import Base
    from app.db.session import get_engine

    Base.metadata.create_all(get_engine())


def _make_source(fixtures: Path | None) -> object:
    if fixtures is not None:
        from app.trustmrr.fixtures import FixtureClient

        return FixtureClient(fixtures)
    from app.trustmrr.client import TrustMRRClient

    return TrustMRRClient()


@cli.command()
def sync(
    full: bool = typer.Option(False, "--full", help="Sync all startups, not just for-sale."),
    details: bool = typer.Option(
        True, "--details/--no-details", help="Fetch per-startup detail pages."
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Fetch and validate, write nothing."),
    fixtures: Path | None = typer.Option(
        None,
        "--fixtures",
        help="Sync from a local fixture file/dir instead of the live API "
        "(defaults to the bundled archetypes when passed without a value).",
        flag_value=str(DEFAULT_FIXTURES),
    ),
) -> None:
    """Synchronize startups from TrustMRR (or fixtures) into the local database."""
    configure_logging()
    _ensure_schema()
    from app.db.session import session_scope
    from app.trustmrr.sync import SyncService

    source = _make_source(fixtures)
    mode = (
        SyncMode.FIXTURES
        if fixtures is not None
        else (SyncMode.FULL if full else SyncMode.INCREMENTAL)
    )
    with session_scope() as session:
        service = SyncService(session, source)  # type: ignore[arg-type]
        report = service.run(mode=mode, include_details=details, dry_run=dry_run)

    table = Table(title="Sync report" + (" (dry run — nothing written)" if dry_run else ""))
    table.add_column("Metric")
    table.add_column("Value", justify="right")
    for label, value in (
        ("Mode", report.mode),
        ("Pages fetched", report.pages_fetched),
        ("Startups seen", report.startups_seen),
        ("Created", report.startups_created),
        ("Updated", report.startups_updated),
        ("Details fetched", report.details_fetched),
        ("Snapshots written", report.snapshots_written),
        ("Validation warnings", report.warnings),
        ("Errors", len(report.errors)),
    ):
        table.add_row(str(label), str(value))
    console.print(table)
    for err in report.errors:
        console.print(f"[yellow]warning[/yellow] {err['where']}: {err['error']}")


@cli.command()
def timeline(slug: str) -> None:
    """Show how a startup's tracked metrics changed across snapshots."""
    configure_logging()
    _ensure_schema()
    from sqlalchemy import select

    from app.db.models import Startup
    from app.db.session import session_scope
    from app.trustmrr.timeline import compute_timeline

    with session_scope() as session:
        startup = session.scalar(select(Startup).where(Startup.slug == slug))
        if startup is None:
            console.print(f"[red]No startup with slug {slug!r}. Run `trustmrr sync` first.")
            raise typer.Exit(1)
        events = compute_timeline(list(startup.snapshots))
        if not events:
            console.print(
                f"{startup.name}: {len(startup.snapshots)} snapshot(s), no changes yet."
            )
            return
        table = Table(title=f"Timeline — {startup.name} ({slug})")
        for col in ("When", "Field", "Old", "New"):
            table.add_column(col)
        for ev in events:
            table.add_row(
                ev.to_ts.strftime("%Y-%m-%d %H:%M"), ev.label, str(ev.old), str(ev.new)
            )
        console.print(table)


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
