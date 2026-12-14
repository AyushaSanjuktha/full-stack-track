"""Structured JSON logging and OpenTelemetry tracing for the ticket API."""

import json
import logging
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any, Final

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor

SERVICE_NAME: Final = "ticket-api"
SERVICE_VERSION: Final = "1.0.0"

# ``ticket_api.main`` is listed separately because that module attaches its own
# handler (and disables propagation) when no root handler exists.
DEFAULT_LOGGER_NAMES: Final = (
    "ticket_api",
    "ticket_api.main",
    "uvicorn.error",
    "uvicorn.access",
)

_tracer_provider: TracerProvider | None = None


class JsonLogFormatter(logging.Formatter):
    """Render log records as single-line JSON with trace correlation fields."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        context = trace.get_current_span().get_span_context()
        if context.is_valid:
            payload["trace_id"] = format(context.trace_id, "032x")
            payload["span_id"] = format(context.span_id, "016x")
        else:
            payload["trace_id"] = None
            payload["span_id"] = None

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, default=str)


def _is_pytest_handler(handler: logging.Handler) -> bool:
    """Return True for handlers installed by pytest's logging plugin."""
    return type(handler).__module__.split(".", 1)[0] == "_pytest"


def configure_structured_logging(
    logger_names: Iterable[str] = DEFAULT_LOGGER_NAMES,
    level: int = logging.INFO,
) -> None:
    """Send application and Uvicorn log records through the JSON formatter.

    Existing handlers are reformatted in place so repeated calls never add a
    second handler. Handlers installed by pytest are left untouched, and when a
    root handler (for example pytest's capture handler) already owns output, no
    local handler is attached so records keep propagating to it.
    """
    formatter = JsonLogFormatter()

    for name in logger_names:
        logger = logging.getLogger(name)
        logger.setLevel(level)

        handlers = [
            handler
            for handler in logger.handlers
            if not _is_pytest_handler(handler)
        ]
        if handlers:
            for handler in handlers:
                handler.setFormatter(formatter)
            continue

        if logger.handlers or logging.getLogger().handlers:
            continue

        handler = logging.StreamHandler()
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.propagate = False


def configure_tracing(
    service_name: str = SERVICE_NAME,
    service_version: str = SERVICE_VERSION,
) -> TracerProvider:
    """Install a process-wide tracer provider that prints spans to stdout.

    Repeated calls reuse the provider created earlier in this process or one
    that is already installed, so no duplicate provider is registered.
    """
    global _tracer_provider

    if _tracer_provider is not None:
        return _tracer_provider

    current = trace.get_tracer_provider()
    if isinstance(current, TracerProvider):
        _tracer_provider = current
        return current

    provider = TracerProvider(
        resource=Resource.create(
            {
                "service.name": service_name,
                "service.version": service_version,
            }
        )
    )
    provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    trace.set_tracer_provider(provider)
    _tracer_provider = provider
    return provider
