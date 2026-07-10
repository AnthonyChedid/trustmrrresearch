"""SSRF-guard tests (spec §23/§25): schemes, private ranges, metadata, redirects."""

from __future__ import annotations

import httpx
import pytest

from app.research.url_security import (
    URLSecurityError,
    _is_public_ip,
    safe_fetch,
    validate_url,
)


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/file",
        "file:///etc/passwd",
        "gopher://example.com",
        "javascript:alert(1)",
        "http://",
        "http://user:pass@example.com/",
        "http://example.com:8080/admin",
    ],
)
def test_bad_schemes_ports_credentials_rejected(url: str) -> None:
    with pytest.raises(URLSecurityError):
        validate_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://localhost/",
        "http://10.0.0.5/",
        "http://172.16.1.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",  # cloud metadata
        "http://0.0.0.0/",
        "http://[::1]/",
        "http://100.64.0.1/",  # CGNAT
    ],
)
def test_private_and_metadata_addresses_blocked(url: str) -> None:
    with pytest.raises(URLSecurityError, match=r"blocked|no host|resolution"):
        validate_url(url)


def test_public_ip_check() -> None:
    assert _is_public_ip("93.184.216.34") is True
    assert _is_public_ip("127.0.0.1") is False
    assert _is_public_ip("169.254.169.254") is False
    assert _is_public_ip("10.1.2.3") is False
    assert _is_public_ip("::1") is False


def test_dns_resolving_to_private_ip_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.research.url_security.socket.getaddrinfo",
        lambda *a, **k: [(2, 1, 6, "", ("192.168.0.10", 443))],
    )
    with pytest.raises(URLSecurityError, match="non-public"):
        validate_url("https://evil-rebind.example.com/")


def _public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.research.url_security.socket.getaddrinfo",
        lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))],
    )


def test_redirect_to_private_address_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    _public_dns(monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/creds"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(URLSecurityError, match="blocked"):
        safe_fetch("https://example.com/", client)


def test_too_many_redirects_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    _public_dns(monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://example.com/loop"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(URLSecurityError, match="redirects"):
        safe_fetch("https://example.com/", client)


def test_disallowed_content_type_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    _public_dns(monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=b"\x00binary", headers={"Content-Type": "application/octet-stream"}
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(URLSecurityError, match="content type"):
        safe_fetch("https://example.com/file", client)


def test_body_size_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    _public_dns(monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=b"x" * 5000, headers={"Content-Type": "text/html"}
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    page = safe_fetch("https://example.com/", client, max_bytes=1000)
    assert len(page.text) == 1000
