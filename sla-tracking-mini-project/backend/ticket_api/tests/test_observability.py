"""Focused tests for structured JSON logging and OpenTelemetry tracing."""

import json
import logging
import sys
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from opentelemetry.trace import SpanKind, StatusCode

from ticket_api import llm, observability, suggestions
from ticket_api.observability import JsonLogFormatter, configure_tracing

LOGGER_NAME = "ticket_api.tests.observability"
SPAN_NAME = "llm.gemini.generate_content"


def _log_record(
    message: str = "hello %s",
    args: tuple = ("world",),
    *,
    level: int = logging.INFO,
    exc_info=None,
) -> logging.LogRecord:
    return logging.LogRecord(
        LOGGER_NAME,
        level,
        __file__,
        1,
        message,
        args,
        exc_info,
    )


def _format(record: logging.LogRecord) -> dict:
    return json.loads(JsonLogFormatter().format(record))


@pytest.fixture()
def telemetry():
    """A tracer provider whose spans stay in memory for assertions."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider(
        resource=Resource.create({"service.name": "ticket-api-test"})
    )
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    try:
        yield SimpleNamespace(
            provider=provider,
            exporter=exporter,
            tracer=provider.get_tracer("ticket_api.tests"),
        )
    finally:
        provider.shutdown()


class FakeModels:
    def __init__(self):
        self.outcomes = []
        self.requests = []

    def generate_content(self, *, model, contents, config):
        self.requests.append({"model": model, "contents": contents})
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class FakeClient:
    def __init__(self, models: FakeModels):
        self.models = models

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _response(prompt=12, completion=5, total=17):
    return SimpleNamespace(
        usage_metadata=SimpleNamespace(
            prompt_token_count=prompt,
            candidates_token_count=completion,
            total_token_count=total,
        )
    )


@pytest.fixture()
def gemini(monkeypatch, telemetry):
    """Patch the Gemini client, parsing and retries; no network calls."""
    models = FakeModels()
    monkeypatch.setattr(suggestions, "_tracer", telemetry.tracer)
    monkeypatch.setattr(
        suggestions,
        "_create_client",
        lambda api_key, timeout_ms: FakeClient(models),
    )
    monkeypatch.setattr(suggestions, "_build_config", lambda: None)
    monkeypatch.setattr(suggestions, "_retry_delay", lambda: None)
    monkeypatch.setattr(suggestions, "_parse_response", lambda response: object())
    monkeypatch.setattr(llm, "_require_api_key", lambda: "test-api-key")
    return models


# ------------------------------------------------------------------ logging --


def test_json_formatter_outputs_valid_json_with_expected_fields():
    payload = _format(_log_record())

    assert payload["level"] == "INFO"
    assert payload["logger"] == LOGGER_NAME
    assert payload["message"] == "hello world"

    timestamp = datetime.fromisoformat(payload["timestamp"])
    assert timestamp.tzinfo is not None
    assert timestamp.utcoffset().total_seconds() == 0


def test_json_formatter_has_null_trace_fields_without_active_span():
    assert not trace.get_current_span().get_span_context().is_valid

    payload = _format(_log_record())

    assert payload["trace_id"] is None
    assert payload["span_id"] is None


def test_json_formatter_uses_active_span_ids(telemetry):
    with telemetry.tracer.start_as_current_span("log-context") as span:
        payload = _format(_log_record())

    context = span.get_span_context()
    assert payload["trace_id"] == format(context.trace_id, "032x")
    assert payload["span_id"] == format(context.span_id, "016x")


def test_json_formatter_keeps_exception_output_valid_json():
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        record = _log_record(
            "request failed",
            (),
            level=logging.ERROR,
            exc_info=sys.exc_info(),
        )

    payload = _format(record)

    assert payload["level"] == "ERROR"
    assert "RuntimeError: boom" in payload["exception"]


def test_structured_logging_does_not_add_duplicate_handlers():
    probe = logging.getLogger("ticket_api.tests.observability_probe")
    before = list(probe.handlers)

    observability.configure_structured_logging(
        ["ticket_api.tests.observability_probe"]
    )
    observability.configure_structured_logging(
        ["ticket_api.tests.observability_probe"]
    )

    assert probe.handlers == before
    assert probe.level == logging.INFO


# ----------------------------------------------------------------- tracing --


def _span_processors(provider: TracerProvider) -> tuple:
    active = getattr(provider, "_active_span_processor", None)
    return tuple(getattr(active, "_span_processors", ()) or ())


def test_configure_tracing_is_idempotent_and_uses_service_resource():
    first = configure_tracing()
    second = configure_tracing()

    assert second is first
    assert first.resource.attributes["service.name"] == "ticket-api"
    assert (
        first.resource.attributes["service.version"]
        == observability.SERVICE_VERSION
    )

    processors = _span_processors(first)
    console_processors = [
        processor
        for processor in processors
        if isinstance(processor, SimpleSpanProcessor)
        and isinstance(processor.span_exporter, ConsoleSpanExporter)
    ]
    assert console_processors, "ConsoleSpanExporter is not configured"


def test_configured_exporter_receives_finished_spans(telemetry):
    with telemetry.tracer.start_as_current_span("exported-span"):
        pass

    spans = telemetry.exporter.get_finished_spans()

    assert [span.name for span in spans] == ["exported-span"]
    assert spans[0].context.is_valid


def test_gemini_span_records_safe_usage_attributes(gemini, telemetry):
    gemini.outcomes.append(_response())

    result = suggestions.suggest_ticket_with_metrics(
        "Login broken",
        "Cannot log in since this morning",
    )

    spans = telemetry.exporter.get_finished_spans()
    assert len(spans) == 1
    span = spans[0]

    assert span.name == SPAN_NAME
    assert span.kind is SpanKind.INTERNAL
    assert dict(span.attributes) == {
        "llm.provider": "google",
        "llm.model": suggestions.model_name(),
        "llm.prompt_version": suggestions.TRIAGE_PROMPT_VERSION,
        "llm.attempts": 1,
        "llm.latency_ms": result.latency_ms,
        "llm.prompt_tokens": 12,
        "llm.completion_tokens": 5,
        "llm.total_tokens": 17,
    }

    assert result.prompt_tokens == 12
    assert result.completion_tokens == 5
    assert result.total_tokens == 17
    assert result.latency_ms >= 0

    serialized = " ".join(str(value) for value in span.attributes.values())
    for forbidden in (
        "Login broken",
        "Cannot log in",
        "test-api-key",
        "Title:",
    ):
        assert forbidden not in serialized

    assert len(gemini.requests) == 1
    assert gemini.requests[0]["contents"].startswith("Title: Login broken")


def test_gemini_span_omits_missing_token_attributes(gemini, telemetry):
    gemini.outcomes.append(SimpleNamespace())

    result = suggestions.suggest_ticket_with_metrics("Badge", "Badge offline")

    span = telemetry.exporter.get_finished_spans()[0]
    assert result.prompt_tokens is None
    assert "llm.prompt_tokens" not in span.attributes
    assert "llm.completion_tokens" not in span.attributes
    assert "llm.total_tokens" not in span.attributes
    assert span.attributes["llm.latency_ms"] == result.latency_ms


def test_gemini_retry_records_actual_attempts(gemini, telemetry):
    gemini.outcomes.extend(
        [
            httpx.TimeoutException("slow"),
            _response(prompt=3, completion=4, total=7),
        ]
    )

    result = suggestions.suggest_ticket_with_metrics(
        "App crash",
        "Closes immediately on launch",
    )

    span = telemetry.exporter.get_finished_spans()[0]
    assert len(gemini.requests) == 2
    assert span.attributes["llm.attempts"] == 2
    assert span.attributes["llm.total_tokens"] == 7
    assert span.status.status_code is StatusCode.UNSET
    assert result.total_tokens == 7


def test_gemini_failure_marks_span_error(gemini, telemetry, monkeypatch):
    def invalid(_response):
        raise ValueError("Gemini returned an empty response.")

    monkeypatch.setattr(suggestions, "_parse_response", invalid)
    gemini.outcomes.extend([SimpleNamespace(), SimpleNamespace()])

    with pytest.raises(suggestions.SuggestionError):
        suggestions.suggest_ticket_with_metrics(
            "VPN",
            "VPN drops every few minutes",
            max_attempts=2,
        )

    span = telemetry.exporter.get_finished_spans()[0]
    assert len(gemini.requests) == 2
    assert span.attributes["llm.attempts"] == 2
    assert span.status.status_code is StatusCode.ERROR
    assert any(event.name == "exception" for event in span.events)
    assert "llm.prompt_tokens" not in span.attributes


# -------------------------------------------------------- FastAPI integration --


def test_fastapi_request_span_is_parent_of_gemini_span(gemini, telemetry):
    gemini.outcomes.append(_response())
    app = FastAPI()
    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=telemetry.provider,
    )

    @app.post("/suggest")
    async def suggest(payload: dict) -> dict:
        result = await run_in_threadpool(
            suggestions.suggest_ticket_with_metrics,
            payload["title"],
            payload["description"],
        )
        return {"latency_ms": result.latency_ms}

    with TestClient(app) as client:
        response = client.post(
            "/suggest",
            json={
                "title": "Login broken",
                "description": "Cannot log in since this morning",
            },
        )

    assert response.status_code == 200

    spans = telemetry.exporter.get_finished_spans()
    server_spans = [span for span in spans if span.kind is SpanKind.SERVER]
    assert len(server_spans) == 1
    server = server_spans[0]
    assert server.name.startswith("POST")
    status_code = server.attributes.get(
        "http.status_code",
        server.attributes.get("http.response.status_code"),
    )
    assert status_code == 200

    gemini_spans = [span for span in spans if span.name == SPAN_NAME]
    assert len(gemini_spans) == 1
    child = gemini_spans[0]

    assert server.context.trace_id == child.context.trace_id
    assert child.parent is not None
    assert child.parent.span_id == server.context.span_id
    assert child.parent.trace_id == server.context.trace_id
    assert child.attributes["llm.attempts"] == 1
