"""Structured JSON logging with correlation IDs for the Modular BirdNET System.

Provides:
- JSON-formatted log output with consistent fields (timestamp, level, service, message, context)
- Correlation ID tracking across services using contextvars
- Context managers for request tracing
- Configurable log levels (DEBUG, INFO, WARN, ERROR, CRITICAL)
"""

from __future__ import annotations

import json
import logging
import uuid
from contextvars import ContextVar
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Generator

# Context variable for correlation ID tracking across async boundaries
correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)


class JSONFormatter(logging.Formatter):
    """Formats log records as structured JSON with consistent fields."""

    def __init__(self, service_name: str = "unknown") -> None:
        super().__init__()
        self.service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        log_entry: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "service": self.service_name,
            "message": record.getMessage(),
            "logger": record.name,
        }

        # Attach correlation ID if present
        cid = correlation_id_var.get()
        if cid is not None:
            log_entry["correlation_id"] = cid

        # Merge any extra context passed via the `extra` kwarg
        if hasattr(record, "context") and isinstance(record.context, dict):
            log_entry["context"] = record.context

        # Include exception info when present
        if record.exc_info and record.exc_info[0] is not None:
            log_entry["exception"] = self.formatException(record.exc_info)

        return json.dumps(log_entry, default=str)


def setup_logging(service_name: str, level: str = "INFO") -> None:
    """Configure the root logger with JSON formatting for a service.

    Args:
        service_name: Name of the service (e.g. "listener", "decoder", "api").
        level: Log level string – DEBUG, INFO, WARN/WARNING, ERROR, or CRITICAL.
    """
    resolved_level = _resolve_level(level)

    root = logging.getLogger()
    root.setLevel(resolved_level)

    # Avoid duplicate handlers on repeated calls
    root.handlers.clear()

    handler = logging.StreamHandler()
    handler.setLevel(resolved_level)
    handler.setFormatter(JSONFormatter(service_name=service_name))
    root.addHandler(handler)


def get_logger(name: str) -> logging.Logger:
    """Return a logger that inherits the JSON formatter set up by ``setup_logging``.

    Args:
        name: Typically ``__name__`` of the calling module.
    """
    return logging.getLogger(name)


@contextmanager
def request_trace(correlation_id: str | None = None) -> Generator[str, None, None]:
    """Context manager that sets a correlation ID for the duration of a block.

    If no *correlation_id* is supplied, a new UUID-4 is generated.  The ID is
    stored in a ``ContextVar`` so it propagates across ``await`` boundaries and
    is automatically included in every JSON log entry.

    Usage::

        with request_trace() as cid:
            logger.info("handling request")
    """
    cid = correlation_id if correlation_id is not None else uuid.uuid4().hex
    token = correlation_id_var.set(cid)
    try:
        yield cid
    finally:
        correlation_id_var.reset(token)


def _resolve_level(level: str) -> int:
    """Map a level name to a ``logging`` constant, accepting 'WARN' as alias."""
    mapping: dict[str, int] = {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARN": logging.WARNING,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
        "CRITICAL": logging.CRITICAL,
    }
    upper = level.upper()
    if upper not in mapping:
        raise ValueError(
            f"Invalid log level '{level}'. "
            f"Must be one of: {', '.join(sorted(mapping.keys()))}"
        )
    return mapping[upper]
