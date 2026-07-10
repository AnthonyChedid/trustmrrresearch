"""Structured logging via structlog.

Authorization headers and API keys must never reach the log stream; the
``_redact`` processor drops or masks anything that looks like a secret.
"""

from __future__ import annotations

import logging
import re
from collections.abc import MutableMapping
from typing import Any

import structlog

_SECRET_KEY_RE = re.compile(r"(api[_-]?key|authorization|token|secret|password)", re.IGNORECASE)
_BEARER_RE = re.compile(r"Bearer\s+\S+", re.IGNORECASE)


def _redact(
    _logger: Any, _name: str, event_dict: "MutableMapping[str, Any]"
) -> "MutableMapping[str, Any]":
    for key, value in list(event_dict.items()):
        if _SECRET_KEY_RE.search(key):
            event_dict[key] = "***REDACTED***"
        elif isinstance(value, str) and _BEARER_RE.search(value):
            event_dict[key] = _BEARER_RE.sub("Bearer ***REDACTED***", value)
    return event_dict


def configure_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(level=level, format="%(message)s")
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _redact,
            structlog.processors.StackInfoRenderer(),
            structlog.dev.ConsoleRenderer(colors=False),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)  # type: ignore[no-any-return]
