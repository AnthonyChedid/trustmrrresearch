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
    limit: int | None = typer.Option(
        None, "--limit", min=1, help="Stop after syncing this many startup listings."
    ),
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
        report = service.run(
            mode=mode,
            include_details=details,
            dry_run=dry_run,
            max_startups=limit,
        )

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
def screen(
    all_startups: bool = typer.Option(
        False, "--all", help="Score every synced startup, not just those for sale."
    ),
) -> None:
    """Run the deterministic quantitative screen and store scores + red flags."""
    configure_logging()
    _ensure_schema()
    from app.analysis.screen import ScreeningService, latest_flags, latest_scores
    from app.db.session import session_scope
    from app.scoring_config import load_scoring_config

    config = load_scoring_config()
    with session_scope() as session:
        service = ScreeningService(session, config)
        report = service.run(only_for_sale=not all_startups)
        session.flush()
        pairs = latest_scores(session)
        flags = latest_flags(session, report.run_id)

        table = Table(
            title=f"Screening run #{report.run_id} — model {config.model_version} "
            f"({report.scored} scored)"
        )
        for col in ("#", "Company", "Score", "Conf", "MENA", "Fit", "Tier", "Flags", "Verdict"):
            table.add_column(col)
        for startup, score in pairs:
            crit = sum(1 for f in flags.get(startup.id, []) if f.severity == "critical")
            high = sum(1 for f in flags.get(startup.id, []) if f.severity == "high")
            table.add_row(
                str(score.overall_rank),
                startup.name,
                f"{score.overall_score:.0f}",
                f"{score.confidence_score:.0f}",
                f"{score.mena_score:.0f}" if score.mena_score is not None else "—",
                f"{score.operator_fit_score:.0f}"
                if score.operator_fit_score is not None
                else "—",
                score.budget_tier or "no price",
                f"{crit}C/{high}H",
                score.recommendation,
            )
        console.print(table)
    if report.skipped_no_snapshot:
        console.print(
            f"[yellow]{report.skipped_no_snapshot} startup(s) skipped (no snapshots)."
        )


@cli.command()
def research(
    limit: int | None = typer.Option(None, "--limit", help="Max companies this run."),
    include_all: bool = typer.Option(
        False, "--all", help="Queue research for every scored startup, not just the shortlist."
    ),
    offline: bool = typer.Option(
        False, "--offline", help="No network calls: build the queue and record missing evidence."
    ),
    queue_only: bool = typer.Option(
        False, "--queue-only", help="Only build the research queue; do not fetch anything."
    ),
) -> None:
    """Research the shortlist: first-party website + optional search providers.

    This is the explicit user action required before any high-cost research
    runs (spec §23) — nothing here runs automatically.
    """
    configure_logging()
    _ensure_schema()
    from app.config import get_settings
    from app.db.session import session_scope
    from app.research.pipeline import ResearchService, build_research_queue

    settings = get_settings()
    with session_scope() as session:
        created = build_research_queue(
            session, settings.research_shortlist_size, include_all=include_all
        )
        console.print(f"Research queue: {created} new task(s).")
        if queue_only:
            return
        service = ResearchService(session, settings, offline=offline)
        report = service.run(limit=limit)
    console.print(
        f"Processed {report.tasks_processed} task(s), stored {report.sources_stored} "
        f"source(s), {report.failures} failure(s)."
    )
    for note in report.notes:
        console.print(f"[yellow]{note}")
    if report.tasks_processed:
        console.print(
            "Re-run [bold]trustmrr screen[/bold] to fold new evidence into confidence scores."
        )


@cli.command()
def memo(
    slug: str = typer.Argument(..., help="Startup slug (see `trustmrr screen` output)."),
    no_llm: bool = typer.Option(
        False, "--no-llm", help="Skip LLM narrative sections even if a key is configured."
    ),
) -> None:
    """Generate an investment memo for one startup (LLM optional, budget-capped)."""
    configure_logging()
    _ensure_schema()
    from app.config import get_settings
    from app.db.session import session_scope
    from app.llm.memo import MemoService
    from app.llm.provider import BudgetGuard, get_llm_provider
    from app.scoring_config import load_scoring_config

    settings = get_settings()
    provider = None if no_llm else get_llm_provider(settings)
    if provider is None and not no_llm:
        console.print(
            "[yellow]No OPENAI_API_KEY — memo will use rule-based narrative sections."
        )
    with session_scope() as session:
        service = MemoService(
            session,
            load_scoring_config(),
            provider=provider,
            budget=BudgetGuard(settings),
            settings=settings,
        )
        result = service.generate(slug)
        console.print(
            f"Memo v{result.version} for {slug}: verdict "
            f"[bold]{result.final_verdict}[/bold], {len(result.sections)} sections."
        )
    console.print("Render it to markdown with `trustmrr report`.")


@cli.command()
def report(
    out: Path | None = typer.Option(
        None, "--out", help="Output directory (default REPORT_DIRECTORY)."
    ),
) -> None:
    """Generate the screening report, IC report, and memo renderings."""
    configure_logging()
    _ensure_schema()
    from app.config import get_settings
    from app.db.session import session_scope
    from app.reports.generate import ReportService
    from app.scoring_config import load_scoring_config

    out_dir = out or get_settings().report_dir
    with session_scope() as session:
        service = ReportService(session, load_scoring_config())
        written = service.export_all(Path(out_dir))
    console.print(f"Wrote {len(written)} file(s) to {out_dir}:")
    for path in written:
        console.print(f"  - {path}")


@cli.command()
def export(
    out: Path | None = typer.Option(
        None, "--out", help="Output directory (default REPORT_DIRECTORY/exports)."
    ),
) -> None:
    """Write the full export set (CSV/JSON/HTML/memos) for manual analysis."""
    configure_logging()
    _ensure_schema()
    from app.config import get_settings
    from app.db.session import session_scope
    from app.reports.generate import ReportService
    from app.scoring_config import load_scoring_config

    out_dir = out or (get_settings().report_dir / "exports")
    with session_scope() as session:
        written = ReportService(session, load_scoring_config()).export_all(Path(out_dir))
    console.print(f"Wrote {len(written)} file(s) to {out_dir}.")


@cli.command("run-all")
def run_all(
    fixtures: bool = typer.Option(
        False, "--fixtures", help="Use bundled fixture data instead of the live API."
    ),
    memos: int = typer.Option(3, "--memos", help="Generate memos for the top N companies."),
    offline: bool = typer.Option(
        False, "--offline", help="Skip all research network calls."
    ),
) -> None:
    """Full pipeline: sync → screen → research → re-screen → memos → reports."""
    configure_logging()
    _ensure_schema()
    from sqlalchemy import select as sa_select

    from app.config import get_settings
    from app.db.models import Score, Startup
    from app.db.session import session_scope
    from app.llm.memo import MemoService
    from app.llm.provider import BudgetGuard, get_llm_provider
    from app.reports.generate import ReportService
    from app.research.pipeline import ResearchService, build_research_queue
    from app.scoring_config import load_scoring_config
    from app.trustmrr.sync import SyncService

    settings = get_settings()
    config = load_scoring_config()
    source = _make_source(DEFAULT_FIXTURES if fixtures else None)
    with session_scope() as session:
        console.rule("1/5 sync")
        sync_report = SyncService(session, source).run(  # type: ignore[arg-type]
            mode=SyncMode.FIXTURES if fixtures else SyncMode.INCREMENTAL
        )
        console.print(
            f"synced {sync_report.startups_seen} startups "
            f"({sync_report.snapshots_written} snapshots)"
        )

        console.rule("2/5 screen")
        from app.analysis.screen import ScreeningService

        screen_report = ScreeningService(session, config).run()
        console.print(f"scored {screen_report.scored} startups")

        console.rule("3/5 research")
        created = build_research_queue(session, settings.research_shortlist_size)
        research = ResearchService(session, settings, offline=offline or fixtures)
        research_report = research.run()
        console.print(
            f"queued {created}, processed {research_report.tasks_processed}, "
            f"stored {research_report.sources_stored} sources"
        )
        # fold research evidence back into confidence
        ScreeningService(session, config).run()

        console.rule("4/5 memos")
        provider = get_llm_provider(settings)
        memo_service = MemoService(
            session, config, provider=provider, budget=BudgetGuard(settings),
            settings=settings,
        )
        top = session.scalars(
            sa_select(Score).order_by(Score.scoring_run_id.desc(), Score.overall_rank)
        ).all()
        latest_run = top[0].scoring_run_id if top else None
        done = 0
        for score in (s for s in top if s.scoring_run_id == latest_run):
            if done >= memos:
                break
            startup = session.get(Startup, score.startup_id)
            if startup is None:
                continue
            memo_service.generate(startup.slug)
            console.print(f"memo: {startup.slug}")
            done += 1

        console.rule("5/5 reports")
        written = ReportService(session, config).export_all(settings.report_dir)
        console.print(f"wrote {len(written)} report/export file(s) to {settings.report_dir}")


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
