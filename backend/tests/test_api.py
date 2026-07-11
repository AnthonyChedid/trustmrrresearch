"""API integration tests over the fixture universe (TestClient, isolated DB)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.analysis.screen import ScreeningService
from app.api.deps import get_db
from app.config import Settings
from app.enums import SyncMode
from app.llm.memo import MemoService
from app.main import app
from app.scoring_config import load_scoring_config
from app.trustmrr.fixtures import FixtureClient
from app.trustmrr.sync import SyncService
from tests.conftest import FIXTURES_DIR

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "scoring.yaml"


@pytest.fixture()
def client(db: Session, tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(_env_file=None, RAW_SNAPSHOT_DIRECTORY=str(tmp_path / "raw"))
    SyncService(db, FixtureClient(FIXTURES_DIR / "trustmrr"), settings).run(
        mode=SyncMode.FIXTURES
    )
    ScreeningService(db, load_scoring_config(CONFIG_PATH)).run()
    MemoService(db, load_scoring_config(CONFIG_PATH), settings=settings).generate(
        "dukkan-flow"
    )
    db.commit()

    def _override() -> Iterator[Session]:
        yield db

    app.dependency_overrides[get_db] = _override
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_overview(client: TestClient) -> None:
    data = client.get("/api/overview").json()
    assert data["startups_synced"] == 13
    assert data["startups_for_sale"] == 13
    assert data["scored"] == 13
    assert data["total_asking_usd"] > 0
    assert sum(data["score_histogram"]) == 13
    assert data["last_sync"]["mode"] == "fixtures"
    assert data["last_screen"]["startups_scored"] == 13


def test_startup_table_and_filters(client: TestClient) -> None:
    rows = client.get("/api/startups").json()
    assert len(rows) == 13
    assert {"slug", "overall_score", "recommendation", "mrr_usd"} <= set(rows[0])
    # ranked descending by the latest run
    assert rows[0]["overall_rank"] == 1

    tiered = client.get("/api/startups", params={"tier": "under_20k"}).json()
    assert {r["slug"] for r in tiered} == {"quicknotes", "instascrape"}

    no_crit = client.get("/api/startups", params={"exclude_critical": True}).json()
    assert all(r["critical_flags"] == 0 for r in no_crit)
    assert len(no_crit) < 13

    cheap = client.get("/api/startups", params={"max_price_usd": 50000}).json()
    assert all(r["asking_price_usd"] <= 50000 for r in cheap)
    assert "ghostmetrics" not in {r["slug"] for r in cheap}  # no price -> excluded


def test_startup_detail_full_explanation(client: TestClient) -> None:
    data = client.get("/api/startups/dukkan-flow").json()
    assert data["startup"]["name"] == "DukkanFlow"
    assert data["score"]["dimension_scores"]["mena_suitability"]["raw_score"] >= 70
    # score explanation completeness: weights + formulas visible
    for dim in data["score"]["dimension_scores"].values():
        assert "formula" in dim and "weight" in dim
    assert data["calculated_metrics"]["price_to_annual_revenue"]["value"] is not None
    assert data["memo"] is not None
    assert len(data["memo"]["sections"]) == 23
    assert data["snapshots"] and data["snapshots"][-1]["mrr_usd"] == 5600.0


def test_startup_detail_404(client: TestClient) -> None:
    assert client.get("/api/startups/nope").status_code == 404


def test_rankings_families(client: TestClient) -> None:
    data = client.get("/api/rankings").json()
    for family in (
        "best_overall", "tier:under_20k", "tier:20k_50k", "tier:50k_100k",
        "tier:over_100k", "best_mena", "best_global_from_lebanon",
        "best_technical_turnaround", "best_value", "lowest_risk",
        "highest_upside_speculative",
    ):
        assert family in data, family
    assert data["best_mena"][0]["slug"] == "dukkan-flow"
    tier_slugs = {e["slug"] for e in data["tier:under_20k"]}
    assert "ghostmetrics" not in tier_slugs


def test_compare_validates_count(client: TestClient) -> None:
    assert client.get("/api/compare", params={"slugs": "flowmetric"}).status_code == 400
    data = client.get(
        "/api/compare", params={"slugs": "flowmetric,dukkan-flow"}
    ).json()
    assert len(data) == 2
    assert {d["startup"]["slug"] for d in data} == {"flowmetric", "dukkan-flow"}


def test_research_queue_endpoint(client: TestClient) -> None:
    data = client.get("/api/research/queue").json()
    assert "tasks" in data and "llm_total_cost_usd" in data
    assert "explicit user action" in data["note"]


def test_settings_roundtrip_and_masking(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Configure fake secrets and prove their values never reach the response.
    fake = Settings(
        _env_file=None,
        TRUSTMRR_API_KEY="tmrr_FAKE_SECRET_123",
        ANTHROPIC_API_KEY="sk-ant-FAKE_SECRET_456",
    )
    monkeypatch.setattr("app.api.routes.get_settings", lambda: fake)

    data = client.get("/api/settings").json()
    assert data["scoring"]["weights"]["valuation_attractiveness"] == 15
    text = str(data)
    assert "FAKE_SECRET_123" not in text and "FAKE_SECRET_456" not in text
    assert data["trustmrr_key_configured"] is True
    assert data["llm"]["anthropic_key_configured"] is True

    # update weights via override
    new_weights = dict(data["scoring"]["weights"])
    new_weights["valuation_attractiveness"] = 20.0
    new_weights["revenue_quality"] = 7.0
    resp = client.put("/api/settings", json={"weights": new_weights})
    assert resp.status_code == 200
    updated = client.get("/api/settings").json()
    assert updated["scoring"]["weights"]["valuation_attractiveness"] == 20.0

    # invalid weights rejected with 422
    bad = dict(new_weights)
    bad["valuation_attractiveness"] = 90.0
    assert client.put("/api/settings", json={"weights": bad}).status_code == 422

    # reset
    assert client.delete("/api/settings/overrides").json()["overrides"] == {}
