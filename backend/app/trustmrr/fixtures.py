"""Fixture-backed implementation of the client interface.

Reads a master ``startups.json`` (a list of detail-shaped objects) and serves
paginated list responses and detail responses through the exact same code path
the live client uses — so sync, screening, and reports run end-to-end with no
API key and no network access.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.trustmrr.client import MAX_PAGE_LIMIT, ApiResponse, TrustMRRNotFound

_LIST_FIELDS = {
    "name", "slug", "icon", "description", "website", "country", "foundedDate",
    "category", "paymentProvider", "targetAudience", "revenue", "customers",
    "activeSubscriptions", "askingPrice", "profitMarginLast30Days", "growth30d",
    "growthMRR30d", "multiple", "rank", "visitorsLast30Days",
    "googleSearchImpressionsLast30Days", "revenuePerVisitor", "onSale",
    "firstListedForSaleAt", "xHandle",
}  # fmt: skip


class FixtureClient:
    """Drop-in :class:`~app.trustmrr.client.StartupSource` backed by JSON files."""

    def __init__(self, fixtures_path: str | Path) -> None:
        path = Path(fixtures_path)
        file = path / "startups.json" if path.is_dir() else path
        if not file.exists():
            raise FileNotFoundError(
                f"Fixture file not found: {file}. Expected startups.json with "
                '{"startups": [...detail objects...]}'
            )
        with file.open("r", encoding="utf-8") as fh:
            payload = json.load(fh)
        self._startups: list[dict[str, Any]] = payload["startups"]

    def _to_list_item(self, detail: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in detail.items() if k in _LIST_FIELDS}

    def list_startups(self, page: int = 1, **filters: Any) -> ApiResponse:
        on_sale = filters.get("on_sale")
        limit = min(int(filters.get("limit", MAX_PAGE_LIMIT)), MAX_PAGE_LIMIT)
        rows = self._startups
        if on_sale is not None:
            rows = [r for r in rows if bool(r.get("onSale")) is bool(on_sale)]
        start = (page - 1) * limit
        chunk = rows[start : start + limit]
        body = {
            "data": [self._to_list_item(r) for r in chunk],
            "meta": {
                "total": len(rows),
                "page": page,
                "limit": limit,
                "hasMore": start + limit < len(rows),
            },
        }
        params: dict[str, Any] = {"page": page, "limit": limit}
        if on_sale is not None:
            params["onSale"] = "true" if on_sale else "false"
        return ApiResponse(
            endpoint="/startups",
            params=params,
            status_code=200,
            body=body,
            retrieved_at=datetime.now(UTC),
            rate_limit={},
        )

    def iter_startup_pages(self, **filters: Any) -> Iterator[ApiResponse]:
        page = 1
        while True:
            response = self.list_startups(page=page, **filters)
            yield response
            if not response.body["meta"]["hasMore"]:
                break
            page += 1

    def get_startup(self, slug: str) -> ApiResponse:
        for row in self._startups:
            if row.get("slug") == slug:
                return ApiResponse(
                    endpoint=f"/startups/{slug}",
                    params={},
                    status_code=200,
                    body={"data": row},
                    retrieved_at=datetime.now(UTC),
                    rate_limit={},
                )
        raise TrustMRRNotFound(f"Fixture startup not found: {slug}")
