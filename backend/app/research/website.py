"""First-party website research: fetch a startup's own site safely.

Respects robots.txt, stays on the same registered domain, fetches at most
``max_pages`` pages (home + pricing/terms/privacy/docs/changelog when linked),
and stores plain-text excerpts. Page content is untrusted data — it is stored
and analyzed, never followed as instructions.
"""

from __future__ import annotations

import hashlib
import urllib.robotparser
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.enums import SourceStatus, SourceType
from app.logging_setup import get_logger
from app.research.url_security import URLSecurityError, safe_fetch, validate_url

log = get_logger(__name__)

USER_AGENT = "trustmrr-deal-screener-research/0.1 (+local analyst tool)"
EXCERPT_CHARS = 3000

PAGE_HINTS: list[tuple[SourceType, tuple[str, ...]]] = [
    (SourceType.PRICING_PAGE, ("pricing", "plans", "price")),
    (SourceType.TERMS_PAGE, ("terms", "tos", "legal")),
    (SourceType.PRIVACY_PAGE, ("privacy",)),
    (SourceType.DOCUMENTATION, ("docs", "documentation", "changelog", "help")),
]


@dataclass
class SourceRecord:
    url: str
    domain: str
    page_title: str | None
    source_type: SourceType
    status: SourceStatus
    excerpt: str | None
    content_sha256: str | None
    is_first_party: bool
    error: str | None = None


def _extract(html: str) -> tuple[str | None, str]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    title = soup.title.get_text(strip=True) if soup.title else None
    text = " ".join(soup.get_text(" ", strip=True).split())
    return title, text


def _classify_link(href: str) -> SourceType | None:
    lowered = href.lower()
    for source_type, hints in PAGE_HINTS:
        if any(h in lowered for h in hints):
            return source_type
    return None


class WebsiteResearcher:
    def __init__(self, timeout: float = 20.0, max_pages: int = 6) -> None:
        self._timeout = timeout
        self._max_pages = max_pages

    def _robots_allows(self, client: httpx.Client, base_url: str) -> bool:
        robots_url = urljoin(base_url, "/robots.txt")
        parser = urllib.robotparser.RobotFileParser()
        try:
            page = safe_fetch(robots_url, client)
            if page.status_code >= 400:
                return True  # no robots file -> allowed
            parser.parse(page.text.splitlines())
        except (URLSecurityError, httpx.HTTPError):
            return True
        return parser.can_fetch(USER_AGENT, base_url)

    def research(self, website: str) -> list[SourceRecord]:
        records: list[SourceRecord] = []
        try:
            validate_url(website)
        except URLSecurityError as exc:
            return [
                SourceRecord(
                    url=website,
                    domain=urlparse(website).netloc or "?",
                    page_title=None,
                    source_type=SourceType.COMPANY_WEBSITE,
                    status=SourceStatus.BLOCKED_SECURITY,
                    excerpt=None,
                    content_sha256=None,
                    is_first_party=True,
                    error=str(exc),
                )
            ]

        domain = urlparse(website).netloc.lower()
        with httpx.Client(
            timeout=self._timeout, headers={"User-Agent": USER_AGENT}
        ) as client:
            if not self._robots_allows(client, website):
                return [
                    SourceRecord(
                        url=website,
                        domain=domain,
                        page_title=None,
                        source_type=SourceType.COMPANY_WEBSITE,
                        status=SourceStatus.BLOCKED_ROBOTS,
                        excerpt=None,
                        content_sha256=None,
                        is_first_party=True,
                        error="robots.txt disallows fetching",
                    )
                ]

            queue: list[tuple[str, SourceType]] = [(website, SourceType.COMPANY_WEBSITE)]
            seen: set[str] = set()
            while queue and len(records) < self._max_pages:
                url, source_type = queue.pop(0)
                if url in seen:
                    continue
                seen.add(url)
                try:
                    page = safe_fetch(url, client)
                except (URLSecurityError, httpx.HTTPError) as exc:
                    records.append(
                        SourceRecord(
                            url=url,
                            domain=domain,
                            page_title=None,
                            source_type=source_type,
                            status=SourceStatus.FAILED,
                            excerpt=None,
                            content_sha256=None,
                            is_first_party=True,
                            error=str(exc)[:500],
                        )
                    )
                    continue
                title, text = _extract(page.text)
                records.append(
                    SourceRecord(
                        url=url,
                        domain=domain,
                        page_title=title,
                        source_type=source_type,
                        status=SourceStatus.FETCHED,
                        excerpt=text[:EXCERPT_CHARS] or None,
                        content_sha256=hashlib.sha256(page.text.encode()).hexdigest(),
                        is_first_party=True,
                    )
                )
                if source_type == SourceType.COMPANY_WEBSITE:
                    soup = BeautifulSoup(page.text, "html.parser")
                    for a in soup.find_all("a", href=True):
                        href = urljoin(url, str(a["href"]))
                        if urlparse(href).netloc.lower() != domain:
                            continue  # same-domain only
                        classified = _classify_link(href)
                        if classified and all(href != q[0] for q in queue):
                            queue.append((href, classified))
        return records
