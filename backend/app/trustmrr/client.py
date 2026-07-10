"""TrustMRR REST API client.

Implements the behaviours required by the spec: client-side rate limiting
(token spacing at ``TRUSTMRR_REQUESTS_PER_MINUTE``), exponential backoff with
``Retry-After`` support, timeouts, pagination, and raw-response capture. The
API key is injected only into the live HTTP header — it is never logged,
stored, or echoed into ``ApiResponse.params``.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx
from tenacity import (
    RetryCallState,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)
from tenacity.wait import wait_base

from app.config import Settings, get_settings
from app.logging_setup import get_logger

log = get_logger(__name__)

MAX_PAGE_LIMIT = 10  # documented API maximum

SORT_OPTIONS = frozenset(
    {
        "revenue-desc", "revenue-asc", "price-desc", "price-asc",
        "multiple-asc", "multiple-desc", "growth-desc", "growth-asc",
        "listed-desc", "listed-asc", "best-deal",
    }
)  # fmt: skip


class TrustMRRError(Exception):
    """Base error for TrustMRR API failures."""


class TrustMRRAuthError(TrustMRRError):
    pass


class TrustMRRNotFound(TrustMRRError):
    pass


class TrustMRRRateLimited(TrustMRRError):
    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class TrustMRRServerError(TrustMRRError):
    pass


@dataclass
class ApiResponse:
    """One captured API exchange (auth header intentionally absent)."""

    endpoint: str
    params: dict[str, Any]
    status_code: int
    body: Any
    retrieved_at: datetime
    rate_limit: dict[str, str] = field(default_factory=dict)


class StartupSource(Protocol):
    """Interface shared by the live client and the fixture client."""

    def list_startups(self, page: int = 1, **filters: Any) -> ApiResponse: ...

    def iter_startup_pages(self, **filters: Any) -> Iterator[ApiResponse]: ...

    def get_startup(self, slug: str) -> ApiResponse: ...


class _RateSpacer:
    """Enforces a minimum interval between requests (client-side rate limit)."""

    def __init__(self, requests_per_minute: int) -> None:
        self._interval = 60.0 / max(requests_per_minute, 1)
        self._last: float | None = None

    def wait(self) -> None:
        now = time.monotonic()
        if self._last is not None:
            remaining = self._interval - (now - self._last)
            if remaining > 0:
                time.sleep(remaining)
        self._last = time.monotonic()


class _RetryAfterWait(wait_base):
    """Honour the server's Retry-After on 429s, else exponential backoff."""

    def __init__(self, fallback: wait_base) -> None:
        self._fallback = fallback

    def __call__(self, retry_state: RetryCallState) -> float:
        outcome = retry_state.outcome
        exc = outcome.exception() if outcome else None
        if isinstance(exc, TrustMRRRateLimited) and exc.retry_after is not None:
            return min(exc.retry_after, 120.0)
        return self._fallback(retry_state)


class TrustMRRClient:
    def __init__(
        self,
        settings: Settings | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        api_key = self._settings.trustmrr_api_key
        if api_key is None or not api_key.get_secret_value():
            raise TrustMRRAuthError(
                "TRUSTMRR_API_KEY is not set. Add it to your environment or .env file "
                "(see .env.example). Fixture mode (`trustmrr sync --fixtures`) works "
                "without a key."
            )
        self._client = httpx.Client(
            base_url=self._settings.trustmrr_base_url,
            headers={
                "Authorization": f"Bearer {api_key.get_secret_value()}",
                "Accept": "application/json",
                "User-Agent": "trustmrr-deal-screener/0.1",
            },
            timeout=self._settings.request_timeout_seconds,
            transport=transport,
        )
        self._spacer = _RateSpacer(self._settings.trustmrr_requests_per_minute)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> TrustMRRClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- low level -----------------------------------------------------------

    def _do_request(self, path: str, params: dict[str, Any]) -> ApiResponse:
        self._spacer.wait()
        try:
            response = self._client.get(path, params=params)
        except httpx.TimeoutException as exc:
            raise TrustMRRServerError(f"TrustMRR request timed out: GET {path}") from exc

        rate_meta = {
            k: v
            for k, v in response.headers.items()
            if k.lower().startswith("x-ratelimit") or k.lower() == "x-request-id"
        }
        if response.status_code == 401:
            raise TrustMRRAuthError(
                "TrustMRR rejected the API key (401). Check TRUSTMRR_API_KEY."
            )
        if response.status_code == 404:
            raise TrustMRRNotFound(f"TrustMRR resource not found: GET {path}")
        if response.status_code == 429:
            retry_after_raw = response.headers.get("Retry-After")
            retry_after: float | None = None
            if retry_after_raw is not None:
                try:
                    retry_after = float(retry_after_raw)
                except ValueError:
                    retry_after = None
            raise TrustMRRRateLimited(
                f"Rate limited on GET {path}", retry_after=retry_after
            )
        if response.status_code >= 500:
            raise TrustMRRServerError(
                f"TrustMRR server error {response.status_code} on GET {path}"
            )
        if response.status_code >= 400:
            raise TrustMRRError(
                f"TrustMRR error {response.status_code} on GET {path}: "
                f"{response.text[:300]}"
            )
        return ApiResponse(
            endpoint=path,
            params=dict(params),
            status_code=response.status_code,
            body=response.json(),
            retrieved_at=datetime.now(UTC),
            rate_limit=rate_meta,
        )

    @retry(
        retry=retry_if_exception_type(
            (TrustMRRRateLimited, TrustMRRServerError, httpx.TransportError)
        ),
        wait=_RetryAfterWait(wait_exponential(multiplier=1, min=1, max=60)),
        stop=stop_after_attempt(5),
        reraise=True,
    )
    def _request(self, path: str, params: dict[str, Any]) -> ApiResponse:
        return self._do_request(path, params)

    # -- public API ----------------------------------------------------------

    def list_startups(
        self,
        page: int = 1,
        limit: int = MAX_PAGE_LIMIT,
        sort: str | None = None,
        on_sale: bool | None = None,
        category: str | None = None,
        min_price: int | None = None,
        max_price: int | None = None,
        min_mrr: int | None = None,
        max_mrr: int | None = None,
    ) -> ApiResponse:
        if sort is not None and sort not in SORT_OPTIONS:
            raise ValueError(f"Unsupported sort {sort!r}; one of {sorted(SORT_OPTIONS)}")
        params: dict[str, Any] = {"page": page, "limit": min(limit, MAX_PAGE_LIMIT)}
        if sort:
            params["sort"] = sort
        if on_sale is not None:
            params["onSale"] = "true" if on_sale else "false"
        if category:
            params["category"] = category
        for key, value in (
            ("minPrice", min_price),
            ("maxPrice", max_price),
            ("minMrr", min_mrr),
            ("maxMrr", max_mrr),
        ):
            if value is not None:
                params[key] = value
        return self._request("/startups", params)

    def iter_startup_pages(self, **filters: Any) -> Iterator[ApiResponse]:
        """Yield every page until the API reports ``hasMore: false``."""
        page = 1
        while True:
            response = self.list_startups(page=page, **filters)
            yield response
            meta = response.body.get("meta", {}) if isinstance(response.body, dict) else {}
            if not meta.get("hasMore"):
                break
            page += 1

    def get_startup(self, slug: str) -> ApiResponse:
        if not slug:
            raise ValueError("slug is required")
        return self._request(f"/startups/{slug}", {})
