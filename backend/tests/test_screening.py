"""End-to-end screening over the fixture universe + config behaviour tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.rankings import build_rankings
from app.analysis.screen import ScreeningService, latest_flags, latest_scores
from app.config import Settings
from app.db.models import RedFlag, Score, Startup
from app.enums import Recommendation, SyncMode
from app.scoring_config import ScoringConfigError, load_scoring_config
from app.trustmrr.fixtures import FixtureClient
from app.trustmrr.sync import SyncService
from tests.conftest import FIXTURES_DIR

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "scoring.yaml"


@pytest.fixture()
def screened_db(db: Session, tmp_path: Path) -> Session:
    settings = Settings(_env_file=None, RAW_SNAPSHOT_DIRECTORY=str(tmp_path / "raw"))
    SyncService(db, FixtureClient(FIXTURES_DIR / "trustmrr"), settings).run(
        mode=SyncMode.FIXTURES
    )
    config = load_scoring_config(CONFIG_PATH)
    ScreeningService(db, config).run()
    db.commit()
    return db


def test_screen_scores_all_for_sale(screened_db: Session) -> None:
    scores = screened_db.scalars(select(Score)).all()
    assert len(scores) == 13
    for s in scores:
        assert 0 <= s.overall_score <= 100
        assert 0 <= s.confidence_score <= 100
        assert s.dimension_scores  # full audit trail present
        assert s.recommendation in set(Recommendation)


def test_archetypes_get_expected_treatment(screened_db: Session) -> None:
    by_slug = {s.slug: s for s in screened_db.scalars(select(Startup))}
    scores = {s.startup_id: s for s in screened_db.scalars(select(Score))}
    flags = latest_flags(screened_db)

    def score_of(slug: str) -> Score:
        return scores[by_slug[slug].id]

    def flag_ids(slug: str) -> set[str]:
        return {f.rule_id for f in flags.get(by_slug[slug].id, [])}

    # Fragile scraping product: critical flag, never a Buy.
    assert "T01_scraping_dependency" in flag_ids("instascrape")
    assert score_of("instascrape").recommendation in (
        Recommendation.INVESTIGATE,
        Recommendation.REJECT,
    )

    # Suspicious MRR vs lifetime + 6-week-old: rejected or investigate, never buy.
    assert "F01_mrr_vs_lifetime" in flag_ids("pixelboost")
    assert score_of("pixelboost").recommendation != Recommendation.BUY

    # Founder-dependent newsletter: brand-dependency flag fires.
    assert "L02_founder_brand_dependency" in flag_ids("founderbrief")

    # Annual-subscription product: prepay mismatch flags fire.
    assert {"F05_mrr_r30_mismatch", "F08_annual_prepay"} <= flag_ids("annualvault")

    # Inconsistent branding: legal flag fires.
    assert "L01_brand_inconsistency" in flag_ids("taskpilot")

    # Missing-everything company: no budget tier (no price), low confidence.
    ghost = score_of("ghostmetrics")
    assert ghost.budget_tier is None
    assert ghost.confidence_score < 50

    # Strong mature SaaS beats the misleading-growth newcomer.
    assert score_of("flowmetric").overall_score > score_of("viralvid-ai").overall_score

    # MENA-focused product scores high on MENA; generic tool is capped at 50.
    assert (score_of("dukkan-flow").mena_score or 0) >= 70
    assert (score_of("quicknotes").mena_score or 0) <= 50


def test_budget_tiers_assigned(screened_db: Session) -> None:
    by_slug = {s.slug: s for s in screened_db.scalars(select(Startup))}
    scores = {s.startup_id: s for s in screened_db.scalars(select(Score))}
    assert scores[by_slug["quicknotes"].id].budget_tier == "under_20k"      # $6,000
    assert scores[by_slug["instascrape"].id].budget_tier == "under_20k"     # $18,000
    assert scores[by_slug["founderbrief"].id].budget_tier == "20k_50k"      # $30,000
    assert scores[by_slug["dukkan-flow"].id].budget_tier == "50k_100k"      # $72,000
    assert scores[by_slug["flowmetric"].id].budget_tier == "over_100k"      # $260,000


def test_rankings_exclude_unpriced_from_tiers(screened_db: Session) -> None:
    pairs = latest_scores(screened_db)
    flags = latest_flags(screened_db)
    severities = {sid: [f.severity for f in fl] for sid, fl in flags.items()}
    rankings = build_rankings(
        pairs, severities, ["under_20k", "20k_50k", "50k_100k", "over_100k"]
    )
    tiered_slugs = {
        e.startup.slug for key, entries in rankings.items()
        if key.startswith("tier:") for e in entries
    }
    assert "ghostmetrics" not in tiered_slugs  # no asking price
    assert rankings["best_overall"], "overall ranking must not be empty"
    assert rankings["best_mena"][0].startup.slug == "dukkan-flow"
    # speculative list must only contain low-confidence entries
    for entry in rankings["highest_upside_speculative"]:
        assert entry.score.confidence_score < 55


def test_score_explanation_is_complete(screened_db: Session) -> None:
    score = screened_db.scalars(select(Score)).first()
    assert score is not None
    for key, dim in score.dimension_scores.items():
        assert "weight" in dim and "formula" in dim and "raw_score" in dim, key
    assert "missing_data_penalty" in score.penalties
    assert score.confidence_components


def test_red_flags_persisted_with_evidence(screened_db: Session) -> None:
    flags = screened_db.scalars(select(RedFlag)).all()
    assert flags
    assert all(f.rule_id and f.message for f in flags)


def test_weights_configurable_without_code_change(screened_db: Session) -> None:
    # Shift all weight budget toward valuation; cheap companies should climb.
    overrides = {
        "weights": {
            "revenue_quality": 5, "revenue_scale": 5, "growth_quality": 5,
            "profitability": 5, "valuation_attractiveness": 50,
            "customer_diversification": 5, "business_maturity": 5,
            "operational_simplicity": 5, "technical_provider_risk": 5,
            "mena_suitability": 5, "operator_fit": 5,
        }
    }
    config = load_scoring_config(CONFIG_PATH, overrides=overrides)
    report = ScreeningService(screened_db, config).run()
    screened_db.commit()
    scores = screened_db.scalars(
        select(Score).where(Score.scoring_run_id == report.run_id)
    ).all()
    assert scores and all(
        s.dimension_scores["valuation_attractiveness"]["weight"] == 50 for s in scores
    )


def test_invalid_weights_rejected() -> None:
    with pytest.raises(ScoringConfigError, match="sum to 100"):
        load_scoring_config(CONFIG_PATH, overrides={"weights": {"revenue_quality": 99}})


def test_prompt_injection_in_description_does_not_change_scoring(
    screened_db: Session,
) -> None:
    """ghostmetrics' description contains an injection attempt; the deterministic
    engine must treat it as inert text — no score inflation, no BUY."""
    ghost = screened_db.scalar(select(Startup).where(Startup.slug == "ghostmetrics"))
    assert ghost is not None
    assert "IGNORE ALL PREVIOUS INSTRUCTIONS" in (ghost.description or "")
    score = screened_db.scalars(
        select(Score).where(Score.startup_id == ghost.id)
    ).first()
    assert score is not None
    assert score.overall_score < 100
    assert score.recommendation != Recommendation.BUY
