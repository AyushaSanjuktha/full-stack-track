from typing import Any

import httpx
import pytest
from google.genai import errors

from ticket_api import llm, suggestions
from ticket_api.schemas import TicketCategory, TicketPriority, TicketSuggestion


class FakeUsageMetadata:
    def __init__(
        self,
        prompt_token_count: int | None = None,
        candidates_token_count: int | None = None,
        total_token_count: int | None = None,
    ) -> None:
        self.prompt_token_count = prompt_token_count
        self.candidates_token_count = candidates_token_count
        self.total_token_count = total_token_count


class FakeResponse:
    def __init__(
        self,
        parsed: TicketSuggestion | dict[str, Any] | None = None,
        text: str | None = None,
        usage_metadata: FakeUsageMetadata | None = None,
    ) -> None:
        self.parsed = parsed
        self.text = text
        self.usage_metadata = usage_metadata


class FakeClient:
    def __init__(
        self,
        responses: list[FakeResponse] | None = None,
        error: BaseException | None = None,
        outcomes: list[FakeResponse | BaseException] | None = None,
    ) -> None:
        self.responses = list(responses or [])
        self.error = error
        self.outcomes = list(outcomes or [])
        self.calls: list[dict[str, Any]] = []
        self.closed = False
        self.models = self

    def __enter__(self) -> "FakeClient":
        return self

    def __exit__(self, *_args: object) -> bool:
        self.closed = True
        return False

    def generate_content(self, **kwargs: Any) -> FakeResponse:
        self.calls.append(kwargs)

        if self.outcomes:
            outcome = self.outcomes.pop(0)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        if self.error is not None:
            raise self.error

        return self.responses.pop(0)


@pytest.fixture(autouse=True)
def gemini_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_TIMEOUT_MS", raising=False)
    monkeypatch.setattr(suggestions, "RETRY_DELAY_SECONDS", 0)


def _patch_client(
    monkeypatch: pytest.MonkeyPatch,
    client: FakeClient,
) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def fake_create_client(api_key: str, timeout_ms: int) -> FakeClient:
        captured["api_key"] = api_key
        captured["timeout_ms"] = timeout_ms
        return client

    monkeypatch.setattr(suggestions, "_create_client", fake_create_client)
    return captured


def test_triage_prompt_loads_from_versioned_file() -> None:
    prompt = suggestions.load_triage_prompt()

    assert suggestions.prompt_version() == "triage_v1"
    assert (suggestions.PROMPTS_DIR / "triage_v1.txt").is_file()
    assert prompt == suggestions.load_triage_prompt("triage_v1")
    assert "hardware, software, network, access" in prompt
    assert "suggested reply" in prompt.lower()


def test_triage_prompt_missing_version_raises() -> None:
    with pytest.raises(RuntimeError, match="Could not load"):
        suggestions.load_triage_prompt("triage_missing")


def test_suggest_ticket_fields_masks_pii_before_gemini(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        responses=[
            FakeResponse(
                parsed={
                    "category": "access",
                    "priority": "high",
                    "suggested_reply": (
                        "Thanks for reaching out. We will help restore access."
                    ),
                }
            )
        ]
    )
    _patch_client(monkeypatch, client)
    title = "Cannot log in as ayusha@example.com"
    description = "Call 9876543210 or +1 415 555 2671."

    suggestions.suggest_ticket_fields(title, description)

    contents = client.calls[0]["contents"]
    assert "Title: Cannot log in as [EMAIL]" in contents
    assert "Call [PHONE] or [PHONE]." in contents
    assert "ayusha@example.com" not in contents
    assert "9876543210" not in contents
    assert "+1 415 555 2671" not in contents
    assert title == "Cannot log in as ayusha@example.com"
    assert description == "Call 9876543210 or +1 415 555 2671."


def test_suggest_ticket_fields_returns_validated_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        responses=[
            FakeResponse(
                parsed={
                    "category": "network",
                    "priority": "high",
                    "suggested_reply": (
                        "Thanks for reporting the outage. Our network team is "
                        "investigating the floor connectivity issue."
                    ),
                }
            )
        ]
    )
    captured = _patch_client(monkeypatch, client)

    result = suggestions.suggest_ticket_fields(
        "Wi-Fi outage",
        "The whole floor cannot connect to Wi-Fi.",
    )

    assert isinstance(result, TicketSuggestion)
    assert result.category == TicketCategory.NETWORK
    assert result.priority == TicketPriority.HIGH
    assert result.suggested_reply.startswith("Thanks for reporting")
    assert captured["api_key"] == "test-api-key"
    assert captured["timeout_ms"] == llm.DEFAULT_TIMEOUT_MS
    assert client.closed is True
    assert len(client.calls) == 1
    assert "Wi-Fi outage" in client.calls[0]["contents"]
    assert client.calls[0]["model"] == suggestions.DEFAULT_MODEL
    config = client.calls[0]["config"]
    assert config.response_mime_type == "application/json"
    assert config.response_schema is TicketSuggestion
    assert config.system_instruction == suggestions.load_triage_prompt()
    assert "suggested reply" in config.system_instruction.lower()


def test_suggest_ticket_fields_accepts_sdk_parsed_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parsed_model = TicketSuggestion(
        category=TicketCategory.SOFTWARE,
        priority=TicketPriority.MEDIUM,
        suggested_reply=(
            "Thanks for the report. Please try restarting the app while our "
            "team reviews the crash."
        ),
    )
    client = FakeClient(responses=[FakeResponse(parsed=parsed_model)])
    _patch_client(monkeypatch, client)

    result = suggestions.suggest_ticket_fields("App crash", "The app closes.")

    assert result == parsed_model
    assert result.suggested_reply == parsed_model.suggested_reply


def test_suggest_ticket_fields_validates_raw_text_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        responses=[
            FakeResponse(
                parsed=None,
                text=(
                    '{"category": "access", "priority": "low", '
                    '"suggested_reply": "We have sent you a password reset link."}'
                ),
            )
        ]
    )
    _patch_client(monkeypatch, client)

    result = suggestions.suggest_ticket_fields(
        "Password reset",
        "I need my password reset.",
    )

    assert result.category == TicketCategory.ACCESS
    assert result.priority == TicketPriority.LOW
    assert result.suggested_reply == "We have sent you a password reset link."


def test_suggest_ticket_fields_retries_once_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        responses=[
            FakeResponse(
                parsed={
                    "category": "unknown",
                    "priority": "high",
                    "suggested_reply": "We are looking into this.",
                }
            ),
            FakeResponse(
                parsed={
                    "category": "hr",
                    "priority": "low",
                    "suggested_reply": (
                        "Thanks for reaching out. Your payslip is available in "
                        "the HR portal."
                    ),
                }
            ),
        ]
    )
    _patch_client(monkeypatch, client)

    result = suggestions.suggest_ticket_fields(
        "Payslip request",
        "I cannot find my latest payslip.",
    )

    assert result.category == TicketCategory.HR
    assert result.priority == TicketPriority.LOW
    assert result.suggested_reply.startswith("Thanks for reaching out")
    assert len(client.calls) == 2


def test_suggest_ticket_fields_retries_blank_suggested_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        responses=[
            FakeResponse(
                parsed={
                    "category": "software",
                    "priority": "low",
                    "suggested_reply": "   ",
                }
            ),
            FakeResponse(
                parsed={
                    "category": "software",
                    "priority": "low",
                    "suggested_reply": "Please try restarting the application.",
                }
            ),
        ]
    )
    _patch_client(monkeypatch, client)

    result = suggestions.suggest_ticket_fields(
        "App problem",
        "The app does not open.",
    )

    assert result.suggested_reply == "Please try restarting the application."
    assert len(client.calls) == 2


def test_suggest_ticket_fields_raises_clear_error_after_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalid_response = FakeResponse(
        parsed={
            "category": "unknown",
            "priority": "high",
            "suggested_reply": "We are looking into this.",
        },
        text=(
            '{"category": "unknown", "priority": "high", '
            '"suggested_reply": "We are looking into this."}'
        ),
    )
    client = FakeClient(responses=[invalid_response, invalid_response])
    _patch_client(monkeypatch, client)

    with pytest.raises(
        suggestions.SuggestionError,
        match="invalid structured output after 2 attempts",
    ):
        suggestions.suggest_ticket_fields("Broken", "Still broken")

    assert len(client.calls) == 2


def test_retry_policy_allows_two_attempts() -> None:
    assert suggestions.MAX_ATTEMPTS == 2
    assert suggestions.DEFAULT_MAX_ATTEMPTS == 2


def _successful_response() -> FakeResponse:
    return FakeResponse(
        parsed={
            "category": "network",
            "priority": "high",
            "suggested_reply": (
                "Thanks for reporting the outage. Our network team is "
                "investigating the floor connectivity issue."
            ),
        }
    )


def test_suggest_ticket_fields_retries_transient_api_error_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        outcomes=[
            errors.ServerError(
                503,
                {"error": {"code": 503, "message": "Temporarily unavailable"}},
            ),
            _successful_response(),
        ]
    )
    _patch_client(monkeypatch, client)

    result = suggestions.suggest_ticket_fields("Wi-Fi outage", "No Wi-Fi.")

    assert result.category == TicketCategory.NETWORK
    assert len(client.calls) == 2


def test_suggest_ticket_fields_retries_rate_limit_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        outcomes=[
            errors.ClientError(
                429,
                {"error": {"code": 429, "message": "Quota exceeded"}},
            ),
            _successful_response(),
        ]
    )
    _patch_client(monkeypatch, client)

    result = suggestions.suggest_ticket_fields("Wi-Fi outage", "No Wi-Fi.")

    assert result.priority == TicketPriority.HIGH
    assert len(client.calls) == 2


def test_suggest_ticket_fields_retries_timeout_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        outcomes=[TimeoutError("slow"), _successful_response()]
    )
    _patch_client(monkeypatch, client)

    result = suggestions.suggest_ticket_fields("Wi-Fi outage", "No Wi-Fi.")

    assert result.category == TicketCategory.NETWORK
    assert len(client.calls) == 2


def test_suggest_ticket_fields_retries_network_error_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        outcomes=[httpx.ConnectError("network down"), _successful_response()]
    )
    _patch_client(monkeypatch, client)

    result = suggestions.suggest_ticket_fields("Wi-Fi outage", "No Wi-Fi.")

    assert result.category == TicketCategory.NETWORK
    assert len(client.calls) == 2


def test_suggest_ticket_fields_does_not_retry_permanent_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = errors.ClientError(
        400,
        {"error": {"code": 400, "message": "Invalid request"}},
    )
    client = FakeClient(error=error)
    _patch_client(monkeypatch, client)

    with pytest.raises(llm.LLMAPIError, match="400"):
        suggestions.suggest_ticket_fields("Title", "Description")

    assert len(client.calls) == 1


def test_suggest_ticket_fields_waits_between_transient_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(suggestions, "RETRY_DELAY_SECONDS", 0.01)
    sleeps: list[float] = []
    monkeypatch.setattr(suggestions.time, "sleep", sleeps.append)
    client = FakeClient(
        outcomes=[
            errors.ServerError(
                503,
                {"error": {"code": 503, "message": "Temporarily unavailable"}},
            ),
            _successful_response(),
        ]
    )
    _patch_client(monkeypatch, client)

    suggestions.suggest_ticket_fields("Wi-Fi outage", "No Wi-Fi.")

    assert sleeps == [0.01]


def test_suggest_ticket_with_metrics_extracts_usage_and_latency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    timestamps = iter([100.0, 100.25])
    monkeypatch.setattr(
        suggestions.time,
        "perf_counter",
        lambda: next(timestamps),
    )
    client = FakeClient(
        responses=[
            FakeResponse(
                parsed={
                    "category": "software",
                    "priority": "medium",
                    "suggested_reply": "Please restart the application.",
                },
                usage_metadata=FakeUsageMetadata(12, 8, 20),
            )
        ]
    )
    _patch_client(monkeypatch, client)

    result = suggestions.suggest_ticket_with_metrics(
        "App crash",
        "The app closes after login.",
    )

    assert result.suggestion.category == TicketCategory.SOFTWARE
    assert result.prompt_tokens == 12
    assert result.completion_tokens == 8
    assert result.total_tokens == 20
    assert result.latency_ms == 250


def test_suggest_ticket_with_metrics_handles_missing_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        responses=[
            FakeResponse(
                parsed={
                    "category": "software",
                    "priority": "medium",
                    "suggested_reply": "Please restart the application.",
                }
            )
        ]
    )
    _patch_client(monkeypatch, client)

    result = suggestions.suggest_ticket_with_metrics(
        "App crash",
        "The app closes after login.",
    )

    assert result.prompt_tokens is None
    assert result.completion_tokens is None
    assert result.total_tokens is None
    assert result.latency_ms >= 0


def test_suggest_ticket_with_metrics_includes_retry_delay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(suggestions, "RETRY_DELAY_SECONDS", 0.25)
    clock = {"now": 100.0}
    monkeypatch.setattr(
        suggestions.time,
        "perf_counter",
        lambda: clock["now"],
    )

    def fake_sleep(seconds: float) -> None:
        clock["now"] += seconds

    monkeypatch.setattr(suggestions.time, "sleep", fake_sleep)
    client = FakeClient(
        outcomes=[
            errors.ServerError(
                503,
                {"error": {"code": 503, "message": "Temporarily unavailable"}},
            ),
            FakeResponse(
                parsed={
                    "category": "network",
                    "priority": "high",
                    "suggested_reply": "Our network team is investigating.",
                }
            ),
        ]
    )
    _patch_client(monkeypatch, client)

    result = suggestions.suggest_ticket_with_metrics(
        "Wi-Fi outage",
        "No Wi-Fi.",
    )

    assert result.latency_ms == 250
    assert len(client.calls) == 2


def test_suggest_ticket_fields_uses_configured_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    client = FakeClient(
        responses=[
            FakeResponse(
                parsed={
                    "category": "finance",
                    "priority": "medium",
                    "suggested_reply": (
                        "Thanks for flagging the invoice. Our finance team will "
                        "review the missing charge."
                    ),
                }
            )
        ]
    )
    _patch_client(monkeypatch, client)

    suggestions.suggest_ticket_fields("Invoice", "An invoice is missing.")

    assert client.calls[0]["model"] == "gemini-test-model"
    assert suggestions.model_name() == "gemini-test-model"


def test_suggest_ticket_fields_requires_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    def unexpected_client(_api_key: str, _timeout_ms: int) -> None:
        pytest.fail("The Gemini client must not be created without an API key.")

    monkeypatch.setattr(suggestions, "_create_client", unexpected_client)

    with pytest.raises(llm.LLMConfigError, match="GEMINI_API_KEY"):
        suggestions.suggest_ticket_fields("Title", "Description")


def test_suggest_ticket_fields_rejects_blank_input() -> None:
    with pytest.raises(ValueError, match="title"):
        suggestions.suggest_ticket_fields("   ", "Description")

    with pytest.raises(ValueError, match="description"):
        suggestions.suggest_ticket_fields("Title", "   ")


def test_suggest_ticket_fields_maps_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = errors.ClientError(
        429,
        {"error": {"code": 429, "message": "Quota exceeded"}},
    )
    client = FakeClient(error=error)
    _patch_client(monkeypatch, client)

    with pytest.raises(llm.LLMRateLimitError, match="rate limit"):
        suggestions.suggest_ticket_fields("Title", "Description")

    assert len(client.calls) == 2


def test_suggest_ticket_fields_maps_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(error=TimeoutError("slow"))
    _patch_client(monkeypatch, client)

    with pytest.raises(llm.LLMTimeoutError, match="timed out"):
        suggestions.suggest_ticket_fields("Title", "Description")

    assert len(client.calls) == 2


def test_suggest_ticket_fields_maps_api_error_without_exposing_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = errors.ServerError(
        500,
        {"error": {"code": 500, "message": "Internal failure"}},
    )
    client = FakeClient(error=error)
    _patch_client(monkeypatch, client)

    with pytest.raises(llm.LLMAPIError) as excinfo:
        suggestions.suggest_ticket_fields("Title", "Description")

    message = str(excinfo.value)
    assert "500" in message
    assert "Internal failure" in message
    assert "test-api-key" not in message
    assert len(client.calls) == 2
