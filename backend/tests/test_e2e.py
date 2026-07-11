"""End-to-end workflow test (spec §25): empty DB → fixtures → screen →
shortlist → mocked research → memo → reports/exports → dashboard rankings."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.screen import ScreeningService
from app.api.deps import get_db
from app.config import Settings
from app.db.models import InvestmentMemo, ResearchSource, Score, Startup
from app.enums import SyncMode
from app.llm.memo import MemoService
from app.llm.provider import BudgetGuard, MockLLMProvider
from app.main import app
from app.reports.generate import ReportService
from app.research.pipeline import ResearchService, build_research_queue
from app.scoring_config import load_scoring_config
from app.trustmrr.fixtures import FixtureClient
from app.trustmrr.sync import SyncService
from tests.conftest import FIXTURES_DIR
from tests.test_research import FakeSearchProvider, FakeWebsiteResearcher

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "scoring.yaml"


@pytest.fixture()
def api_client(db: Session) -> Iterator[TestClient]:
    def _override() -> Iterator[Session]:
        yield db

    app.dependency_overrides[get_db] = _override
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_full_workflow(db: Session, tmp_path: Path, api_client: TestClient) -> None:
    settings = Settings(
        _env_file=None,
        RAW_SNAPSHOT_DIRECTORY=str(tmp_path / "raw"),
        REPORT_DIRECTORY=str(tmp_path / "reports"),
    )
    config = load_scoring_config(CONFIG_PATH)

    # 1-2. Empty DB -> import fixture TrustMRR data.
    assert db.scalars(select(Startup)).first() is None
    sync_report = SyncService(db, FixtureClient(FIXTURES_DIR / "trustmrr"), settings).run(
        mode=SyncMode.FIXTURES
    )
    assert sync_report.startups_seen == 13

    # 3. Screening.
    screen_report = ScreeningService(db, config).run()
    assert screen_report.scored == 13

    # 4. Shortlist -> research queue.
    created = build_research_queue(db, shortlist_size=int(config.research["shortlist_size"]))
    assert created == 13  # small universe: everything makes the default-20 shortlist

    # 5. Mocked research + re-screen to fold evidence into confidence.
    research = ResearchService(
        db, settings,
        website_researcher=FakeWebsiteResearcher(),
        search_provider=FakeSearchProvider(),
    )
    research_report = research.run()
    assert research_report.failures == 0
    assert db.scalars(select(ResearchSource)).first() is not None
    ScreeningService(db, config).run()

    # 6. Memos for the top three (mock LLM).
    memo_service = MemoService(
        db, config, provider=MockLLMProvider(), budget=BudgetGuard(settings),
        settings=settings,
    )
    pairs = sorted(
        db.scalars(select(Score)).all(), key=lambda s: (-s.scoring_run_id, s.overall_rank or 999)
    )
    latest_run = pairs[0].scoring_run_id
    top3 = [s for s in pairs if s.scoring_run_id == latest_run][:3]
    for score in top3:
        startup = db.get(Startup, score.startup_id)
        assert startup is not None
        memo_service.generate(startup.slug)
    assert len(db.scalars(select(InvestmentMemo)).all()) == 3

    # 7. Reports + exports.
    out_dir = tmp_path / "reports"
    written = ReportService(db, config).export_all(out_dir)
    names = {p.name for p in written}
    for expected in (
        "all_startups.csv", "all_startups.json", "ranked_startups.csv",
        "shortlist.csv", "rejected_startups.csv", "red_flags.csv",
        "research_sources.json", "full_screening_report.md",
        "full_screening_report.html", "investment_committee_report.md",
    ):
        assert expected in names, expected
    memo_files = list((out_dir / "investment_memos").glob("*.md"))
    assert len(memo_files) == 3

    # Report content sanity: honest language, citations, no fabrications.
    report_md = (out_dir / "full_screening_report.md").read_text(encoding="utf-8")
    assert "modelled scenarios" in report_md
    assert "seller-reported" in report_md
    html_report = (out_dir / "full_screening_report.html").read_text(encoding="utf-8")
    assert html_report.startswith("<!doctype html>")
    assert "<script" not in html_report.lower()  # self-contained, no scripts
    memo_text = memo_files[0].read_text(encoding="utf-8")
    assert "Sources and confidence" in memo_text

    # Injection text from ghostmetrics must never leak into reports as markup.
    assert "IGNORE ALL PREVIOUS INSTRUCTIONS" not in html_report

    # CSV has stable documented header.
    csv_head = (out_dir / "ranked_startups.csv").read_text(encoding="utf-8").splitlines()[0]
    assert csv_head.startswith("overall_rank,slug,name,category,country,sale_status")

    db.commit()

    # 8. Dashboard displays rankings.
    rows = api_client.get("/api/startups").json()
    assert len(rows) == 13
    assert rows[0]["overall_rank"] == 1
    rankings = api_client.get("/api/rankings").json()
    best = rankings["best_overall"]
    assert best[0]["overall_score"] >= best[-1]["overall_score"]
    detail = api_client.get(f"/api/startups/{rows[0]['slug']}").json()
    assert detail["memo"] is not None or detail["score"] is not None
