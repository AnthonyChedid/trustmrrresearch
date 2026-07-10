"""URL security for the research pipeline (spec §23).

Prevents server-side request forgery: only http/https, only public IPs, no
local-network or cloud-metadata targets, redirects re-validated hop by hop,
response size capped. All retrieved content is treated as untrusted data.

Known limitation (documented in SECURITY.md): validation resolves DNS and then
httpx re-resolves on connect, so a hostile DNS server could in theory rebind
between the two lookups. Acceptable for a local analyst tool; do not expose
the research endpoints to untrusted callers.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

MAX_REDIRECTS = 5
MAX_CONTENT_BYTES = 2_000_000
ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_PORTS = {80, 443, None}
ALLOWED_CONTENT_PREFIXES = ("text/", "application/json", "application/xhtml")


class URLSecurityError(Exception):
    """Raised when a URL fails security validation. Never fetch after this."""


def _is_public_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    # is_global excludes private, loopback, link-local (169.254.0.0/16 — cloud
    # metadata), CGNAT 100.64/10, reserved, multicast, and unspecified ranges.
    return ip.is_global and not ip.is_multicast


def validate_url(url: str) -> str:
    """Validate a URL for outbound research. Returns the normalized URL."""
    try:
        parsed = urlparse(url)
    except ValueError as exc:
        raise URLSecurityError(f"unparseable URL: {url!r}") from exc
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise URLSecurityError(f"scheme {parsed.scheme!r} not allowed (http/https only)")
    if not parsed.hostname:
        raise URLSecurityError(f"URL has no host: {url!r}")
    if parsed.port not in ALLOWED_PORTS:
        raise URLSecurityError(f"port {parsed.port} not allowed (80/443 only)")
    if parsed.username or parsed.password:
        raise URLSecurityError("credentials in URLs are not allowed")

    host = parsed.hostname
    # Literal IPs validated directly; hostnames resolved and every A/AAAA checked.
    try:
        ipaddress.ip_address(host)
        addresses = [host]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, parsed.port or 443, proto=socket.IPPROTO_TCP)
        except socket.gaierror as exc:
            raise URLSecurityError(f"DNS resolution failed for {host!r}") from exc
        addresses = [str(info[4][0]) for info in infos]
    if not addresses:
        raise URLSecurityError(f"no addresses resolved for {host!r}")
    for addr in addresses:
        if not _is_public_ip(addr):
            raise URLSecurityError(
                f"{host!r} resolves to non-public address {addr} — blocked (SSRF guard)"
            )
    return url


@dataclass
class FetchedPage:
    url: str
    final_url: str
    status_code: int
    content_type: str
    text: str


def safe_fetch(
    url: str,
    client: httpx.Client,
    *,
    max_bytes: int = MAX_CONTENT_BYTES,
) -> FetchedPage:
    """Fetch a validated URL, re-validating every redirect hop."""
    current = validate_url(url)
    for _ in range(MAX_REDIRECTS + 1):
        response = client.get(current, follow_redirects=False)
        if response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("Location")
            if not location:
                raise URLSecurityError(f"redirect without Location from {current!r}")
            next_url = str(httpx.URL(current).join(location))
            current = validate_url(next_url)
            continue
        content_type = response.headers.get("Content-Type", "").lower()
        if content_type and not content_type.startswith(ALLOWED_CONTENT_PREFIXES):
            raise URLSecurityError(f"content type {content_type!r} not allowed")
        body = response.content[:max_bytes]
        return FetchedPage(
            url=url,
            final_url=current,
            status_code=response.status_code,
            content_type=content_type,
            text=body.decode(response.encoding or "utf-8", errors="replace"),
        )
    raise URLSecurityError(f"too many redirects (> {MAX_REDIRECTS}) from {url!r}")
