"""Search-provider adapters behind a common interface (spec §12).

Providers are optional: without an API key, ``get_search_provider`` returns
``None`` and the pipeline records the missing evidence instead of fabricating
findings. Results are treated as untrusted data.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import httpx

from app.config import Settings
from app.logging_setup import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    snippet: str
    provider: str


class SearchProvider(Protocol):
    name: str

    def search(self, query: str, max_results: int = 5) -> list[SearchResult]: ...


class TavilyProvider:
    name = "tavily"

    def __init__(self, api_key: str, timeout: float = 20.0) -> None:
        self._api_key = api_key
        self._timeout = timeout

    def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        try:
            response = httpx.post(
                "https://api.tavily.com/search",
                json={
                    "api_key": self._api_key,
                    "query": query,
                    "max_results": max_results,
                    "search_depth": "basic",
                },
                timeout=self._timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("tavily_search_failed", query=query, error=str(exc))
            return []
        return [
            SearchResult(
                title=str(item.get("title", "")),
                url=str(item.get("url", "")),
                snippet=str(item.get("content", ""))[:1000],
                provider=self.name,
            )
            for item in payload.get("results", [])
            if item.get("url")
        ]


class SerpApiProvider:
    name = "serpapi"

    def __init__(self, api_key: str, timeout: float = 20.0) -> None:
        self._api_key = api_key
        self._timeout = timeout

    def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        try:
            response = httpx.get(
                "https://serpapi.com/search",
                params={
                    "engine": "google",
                    "q": query,
                    "num": max_results,
                    "api_key": self._api_key,
                },
                timeout=self._timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("serpapi_search_failed", query=query, error=str(exc))
            return []
        return [
            SearchResult(
                title=str(item.get("title", "")),
                url=str(item.get("link", "")),
                snippet=str(item.get("snippet", ""))[:1000],
                provider=self.name,
            )
            for item in payload.get("organic_results", [])[:max_results]
            if item.get("link")
        ]


def get_search_provider(settings: Settings) -> SearchProvider | None:
    if settings.tavily_api_key and settings.tavily_api_key.get_secret_value():
        return TavilyProvider(settings.tavily_api_key.get_secret_value())
    if settings.serpapi_api_key and settings.serpapi_api_key.get_secret_value():
        return SerpApiProvider(settings.serpapi_api_key.get_secret_value())
    return None
