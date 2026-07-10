"""Research orchestration: queue → website research → search research → sources.

Runs only on the shortlist (top-scored candidates) unless ``all_startups`` is
requested. Degrades gracefully: with no search provider it still fetches the
startup's own site (or skips even that in ``offline`` mode) and records exactly
which evidence is missing — nothing is fabricated.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.base import utcnow
from app.db.models import ResearchSource, ResearchTask, Score, ScoringRun, Startup
from app.enums import (
    Confidence,
    Recommendation,
    ResearchTaskStatus,
    RunStatus,
    SourceStatus,
    SourceType,
)
from app.logging_setup import get_logger
from app.research.adapters import SearchProvider, get_search_provider
from app.research.website import SourceRecord, WebsiteResearcher

log = get_logger(__name__)

REVIEW_DOMAINS = {
    "g2.com": Confidence.HIGH,
    "capterra.com": Confidence.HIGH,
    "trustpilot.com": Confidence.MEDIUM,
    "producthunt.com": Confidence.MEDIUM,
    "news.ycombinator.com": Confidence.MEDIUM,
    "reddit.com": Confidence.LOW,
    "github.com": Confidence.MEDIUM,
}


@dataclass
class ResearchRunReport:
    tasks_processed: int = 0
    sources_stored: int = 0
    failures: int = 0
    skipped: int = 0
    notes: list[str] = field(default_factory=list)


def build_research_queue(
    session: Session, shortlist_size: int, include_all: bool = False
) -> int:
    """Create pending ResearchTasks for the current shortlist. Returns #created."""
    last_run_id = session.scalar(
        select(ScoringRun.id)
        .where(ScoringRun.status == RunStatus.COMPLETED)
        .order_by(ScoringRun.id.desc())
        .limit(1)
    )
    if last_run_id is None:
        raise RuntimeError("No completed screening run — run `trustmrr screen` first.")
    query = (
        select(Score)
        .where(Score.scoring_run_id == last_run_id)
        .order_by(Score.overall_score.desc())
    )
    scores = list(session.scalars(query))
    if not include_all:
        # Shortlist: Buy/Investigate first, then best of the rest, up to N.
        prioritized = [
            s
            for s in scores
            if s.recommendation in (Recommendation.BUY, Recommendation.INVESTIGATE)
        ]
        rest = [s for s in scores if s not in prioritized]
        scores = (prioritized + rest)[:shortlist_size]
    created = 0
    for score in scores:
        open_task = session.scalar(
            select(ResearchTask).where(
                ResearchTask.startup_id == score.startup_id,
                ResearchTask.status.in_(
                    [ResearchTaskStatus.PENDING, ResearchTaskStatus.RUNNING]
                ),
            )
        )
        if open_task:
            continue
        session.add(ResearchTask(startup_id=score.startup_id))
        created += 1
    session.flush()
    return created


class ResearchService:
    def __init__(
        self,
        session: Session,
        settings: Settings | None = None,
        website_researcher: WebsiteResearcher | None = None,
        search_provider: SearchProvider | None = None,
        *,
        offline: bool = False,
    ) -> None:
        self._session = session
        self._settings = settings or get_settings()
        self._offline = offline
        self._website = website_researcher or WebsiteResearcher(
            timeout=self._settings.request_timeout_seconds
        )
        self._search = search_provider or (
            None if offline else get_search_provider(self._settings)
        )

    def _store_record(
        self, task: ResearchTask, startup: Startup, record: SourceRecord
    ) -> None:
        self._session.add(
            ResearchSource(
                startup_id=startup.id,
                research_task_id=task.id,
                url=record.url,
                domain=record.domain,
                page_title=record.page_title,
                source_type=record.source_type,
                reliability=Confidence.LOW,  # first-party: seller-controlled content
                is_first_party=True,
                status=record.status,
                excerpt=record.excerpt,
                content_sha256=record.content_sha256,
                error=record.error,
            )
        )

    def _search_queries(self, startup: Startup) -> list[str]:
        queries = [f'"{startup.name}" reviews']
        if startup.category:
            queries.append(f'"{startup.name}" {startup.category} alternative')
        if startup.x_handle:
            queries.append(f'"{startup.name}" founder @{startup.x_handle}')
        return queries

    def _run_search(self, task: ResearchTask, startup: Startup) -> int:
        assert self._search is not None
        stored = 0
        first_party_domain = (
            urlparse(startup.website).netloc.lower() if startup.website else ""
        )
        for query in self._search_queries(startup):
            for result in self._search.search(query, max_results=5):
                domain = urlparse(result.url).netloc.lower().removeprefix("www.")
                if not domain:
                    continue
                is_first_party = bool(
                    first_party_domain and domain in first_party_domain
                )
                reliability = REVIEW_DOMAINS.get(domain, Confidence.LOW)
                self._session.add(
                    ResearchSource(
                        startup_id=startup.id,
                        research_task_id=task.id,
                        url=result.url,
                        domain=domain,
                        page_title=result.title[:900] or None,
                        source_type=(
                            SourceType.REVIEW_SITE
                            if domain in REVIEW_DOMAINS
                            else SourceType.SEARCH_RESULT
                        ),
                        reliability=reliability if not is_first_party else Confidence.LOW,
                        is_first_party=is_first_party,
                        status=SourceStatus.FETCHED,
                        excerpt=result.snippet or None,
                    )
                )
                stored += 1
        return stored

    def run(self, limit: int | None = None) -> ResearchRunReport:
        report = ResearchRunReport()
        tasks = list(
            self._session.scalars(
                select(ResearchTask)
                .where(ResearchTask.status == ResearchTaskStatus.PENDING)
                .order_by(ResearchTask.id)
            )
        )
        if limit is not None:
            tasks = tasks[:limit]
        if self._search is None:
            report.notes.append(
                "No search provider configured (TAVILY_API_KEY / SERPAPI_API_KEY) — "
                "independent-source research unavailable; first-party site only."
            )
        for task in tasks:
            startup = self._session.get(Startup, task.startup_id)
            if startup is None:
                task.status = ResearchTaskStatus.SKIPPED
                report.skipped += 1
                continue
            task.status = ResearchTaskStatus.RUNNING
            task.started_at = utcnow()
            missing: list[str] = []
            followups: list[str] = []
            sources = 0
            try:
                if startup.website and not self._offline:
                    for record in self._website.research(startup.website):
                        self._store_record(task, startup, record)
                        sources += 1
                elif not startup.website:
                    missing.append("no website listed — cannot do first-party research")
                else:
                    missing.append("offline mode — website research skipped")

                if self._search is not None:
                    stored = self._run_search(task, startup)
                    sources += stored
                    if stored == 0:
                        missing.append("search returned no independent sources")
                else:
                    missing.append("no independent sources (no search provider key)")
                    followups.append(
                        f"Manually search G2/Capterra/Reddit/HN for '{startup.name}'"
                    )

                followups.append(
                    "Request Stripe/provider dashboard screen-share from seller"
                )
                task.status = ResearchTaskStatus.COMPLETED
            except Exception as exc:  # per-company isolation: one failure ≠ run failure
                task.status = ResearchTaskStatus.FAILED
                task.error = str(exc)[:1000]
                report.failures += 1
                log.warning("research_task_failed", slug=startup.slug, error=str(exc))
            task.sources_fetched = sources
            task.missing_evidence = missing
            task.manual_followups = followups
            task.completed_at = utcnow()
            report.tasks_processed += 1
            report.sources_stored += sources
            self._session.flush()
        return report


def independent_source_counts(session: Session) -> dict[int, int]:
    """startup_id -> count of fetched, non-first-party sources (feeds confidence)."""
    rows = session.execute(
        select(ResearchSource.startup_id, func.count())
        .where(
            ResearchSource.is_first_party.is_(False),
            ResearchSource.status == SourceStatus.FETCHED,
        )
        .group_by(ResearchSource.startup_id)
    )
    return {startup_id: count for startup_id, count in rows}
