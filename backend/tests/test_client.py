"""TrustMRR API client tests: auth, pagination, retries, rate limiting."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.trustmrr.client import (
    TrustMRRAuthError,
    TrustMRRClient,
    TrustMRRNotFound,
)


def make_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "TRUSTMRR_API_KEY": "tmrr_test_key_not_real",
        "TRUSTMRR_REQUESTS_PER_MINUTE": 60000,  # effectively no client-side delay in tests
        "_env_file": None,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def page_body(items: list[dict[str, Any]], page: int, total: int, has_more: bool) -> str:
    return json.dumps(
        {"data": items, "meta": {"total": total, "page": page, "limit": 10, "hasMore": has_more}}
    )


def test_missing_api_key_raises_actionable_error() -> None:
    with pytest.raises(TrustMRRAuthError, match="TRUSTMRR_API_KEY"):
        TrustMRRClient(settings=make_settings(TRUSTMRR_API_KEY=None))


def test_auth_header_sent_but_never_in_captured_params() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("Authorization")
        return httpx.Response(200, text=page_body([], 1, 0, False))

    client = TrustMRRClient(
        settings=make_settings(), transport=httpx.MockTransport(handler)
    )
    response = client.list_startups()
    assert seen["auth"] == "Bearer tmrr_test_key_not_real"
    # The captured exchange must never contain the key anywhere.
    assert "tmrr_test_key_not_real" not in json.dumps(response.params)
    assert "tmrr_test_key_not_real" not in json.dumps(response.body)


def test_pagination_iterates_until_has_more_false() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params.get("page", "1"))
        items = [{"name": f"S{page}-{i}", "slug": f"s{page}-{i}"} for i in range(10)]
        return httpx.Response(200, text=page_body(items, page, 25, page < 3))

    client = TrustMRRClient(settings=make_settings(), transport=httpx.MockTransport(handler))
    pages = list(client.iter_startup_pages(on_sale=True))
    assert len(pages) == 3
    assert pages[0].params["onSale"] == "true"


def test_429_respects_retry_after_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: sleeps.append(s))
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(200, text=page_body([], 1, 0, False))

    client = TrustMRRClient(settings=make_settings(), transport=httpx.MockTransport(handler))
    response = client.list_startups()
    assert response.status_code == 200
    assert calls["n"] == 2
    assert sleeps and sleeps[0] == pytest.approx(7.0)


def test_server_errors_retry_then_give_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: None)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    client = TrustMRRClient(settings=make_settings(), transport=httpx.MockTransport(handler))
    from app.trustmrr.client import TrustMRRServerError

    with pytest.raises(TrustMRRServerError):
        client.list_startups()


def test_404_raises_not_found_without_retry() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(404)

    client = TrustMRRClient(settings=make_settings(), transport=httpx.MockTransport(handler))
    with pytest.raises(TrustMRRNotFound):
        client.get_startup("nope")
    assert calls["n"] == 1


def test_rate_limit_headers_captured() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=page_body([], 1, 0, False),
            headers={"X-RateLimit-Remaining": "9", "X-RateLimit-Limit": "10"},
        )

    client = TrustMRRClient(settings=make_settings(), transport=httpx.MockTransport(handler))
    response = client.list_startups()
    assert response.rate_limit["x-ratelimit-remaining"] == "9"


def test_page_limit_clamped_to_documented_max() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert int(request.url.params["limit"]) <= 10
        return httpx.Response(200, text=page_body([], 1, 0, False))

    client = TrustMRRClient(settings=make_settings(), transport=httpx.MockTransport(handler))
    client.list_startups(limit=100)


def test_invalid_sort_rejected_client_side() -> None:
    client = TrustMRRClient(
        settings=make_settings(),
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text="{}")),
    )
    with pytest.raises(ValueError, match="Unsupported sort"):
        client.list_startups(sort="mrr-desc")


def test_secret_str_masks_key_in_settings_repr() -> None:
    settings = make_settings()
    assert "tmrr_test_key_not_real" not in repr(settings)
    assert isinstance(settings.trustmrr_api_key, SecretStr)
