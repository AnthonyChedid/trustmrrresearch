from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.engine import Engine

from app.main import app
from app.scoring_config import load_scoring_config


def test_health() -> None:
    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_all_tables_created(engine: Engine) -> None:
    tables = set(inspect(engine).get_table_names())
    expected = {
        "startups",
        "financial_snapshots",
        "sync_runs",
        "raw_responses",
        "scores",
        "scoring_runs",
        "red_flags",
        "research_tasks",
        "research_sources",
        "analyst_findings",
        "llm_runs",
        "investment_memos",
        "app_settings",
    }
    assert expected <= tables


def test_scoring_config_loads_and_sums_to_100() -> None:
    cfg = load_scoring_config()
    assert abs(sum(cfg.weights.values()) - 100.0) < 0.01
    assert cfg.tier_for_price(15000) is not None
    assert cfg.tier_for_price(15000).key == "under_20k"  # type: ignore[union-attr]
    assert cfg.tier_for_price(None) is None
