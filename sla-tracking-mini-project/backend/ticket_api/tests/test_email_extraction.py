from typing import Any

import pytest
from google.genai import errors

from ticket_api import email_extraction, llm
from ticket_api.email_extraction import EmailExtraction, StructuredOutputError


class FakeResponse:
    def __init__(
        self,
        parsed: EmailExtraction | dict[str, Any] | None = None,
        text: str | None = None,
    ) -> None:
        self.parsed = parsed
        self.text = text


class FakeClient:
    def __init__(
        self,
        responses: list[FakeResponse] | None = None,
        error: BaseException | None = None,
    ) -> None:
        self.responses = list(responses or [])
        self.error = error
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

        if self.error is not None:
            raise self.error

        return self.responses.pop(0)


@pytest.fixture(autouse=True)
def gemini_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_TIMEOUT_MS", raising=False)


def _patch_client(
    monkeypatch: pytest.MonkeyPatch,
    client: FakeClient,
) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def fake_create_client(api_key: str, timeout_ms: int) -> FakeClient:
        captured["api_key"] = api_key
        captured["timeout_ms"] = timeout_ms
        return client

    monkeypatch.setattr(email_extraction, "_create_client", fake_create_client)
    return captured


def test_extract_email_details_returns_validated_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        responses=[
            FakeResponse(
                parsed={
                    "name": "Priya Sharma",
                    "company": "Northwind Traders",
                    "intent": "billing",
                }
            )
        ]
    )
    captured = _patch_client(monkeypatch, client)
    email_text = "From: Priya Sharma <priya.sharma@northwind.example>"

    result = email_extraction.extract_email_details(email_text)

    assert isinstance(result, EmailExtraction)
    assert result.name == "Priya Sharma"
    assert result.company == "Northwind Traders"
    assert result.intent == "billing"
    assert captured["api_key"] == "test-api-key"
    assert captured["timeout_ms"] == llm.DEFAULT_TIMEOUT_MS
    assert client.closed is True
    assert len(client.calls) == 1
    assert client.calls[0]["contents"] == email_text
    assert client.calls[0]["model"] == email_extraction.DEFAULT_MODEL
    config = client.calls[0]["config"]
    assert config.response_mime_type == "application/json"
    assert config.response_schema is EmailExtraction


def test_extract_email_details_accepts_sdk_parsed_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parsed_model = EmailExtraction(
        name="Daniel Okafor",
        company="Brightline Logistics",
        intent="technical support",
    )
    client = FakeClient(responses=[FakeResponse(parsed=parsed_model)])
    _patch_client(monkeypatch, client)

    result = email_extraction.extract_email_details("Broken API request")

    assert result == parsed_model


def test_extract_email_details_validates_raw_text_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        responses=[
            FakeResponse(
                parsed=None,
                text=(
                    '{"name": "Mei Lin", "company": "Harborview Clinic", '
                    '"intent": "account access"}'
                ),
            )
        ]
    )
    _patch_client(monkeypatch, client)

    result = email_extraction.extract_email_details("Locked out of my account")

    assert result.name == "Mei Lin"
    assert result.company == "Harborview Clinic"
    assert result.intent == "account access"


def test_extract_email_details_retries_once_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        responses=[
            FakeResponse(parsed=None, text='{"name": "Carlos Mendes"}'),
            FakeResponse(
                parsed={
                    "name": "Carlos Mendes",
                    "company": "Summit Retail",
                    "intent": "sales",
                }
            ),
        ]
    )
    _patch_client(monkeypatch, client)

    result = email_extraction.extract_email_details("Pricing question")

    assert result.company == "Summit Retail"
    assert result.intent == "sales"
    assert len(client.calls) == 2


def test_extract_email_details_raises_clear_error_after_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalid_response = FakeResponse(
        parsed={"name": "Aisha Bello", "company": ""},
        text='{"name": "Aisha Bello", "company": ""}',
    )
    client = FakeClient(responses=[invalid_response, invalid_response])
    _patch_client(monkeypatch, client)

    with pytest.raises(
        StructuredOutputError,
        match="invalid structured output after 2 attempts",
    ):
        email_extraction.extract_email_details("Feature request")

    assert len(client.calls) == 2


def test_extract_email_details_uses_configured_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    client = FakeClient(
        responses=[
            FakeResponse(
                parsed={
                    "name": "Priya Sharma",
                    "company": "Northwind Traders",
                    "intent": "billing",
                }
            )
        ]
    )
    _patch_client(monkeypatch, client)

    email_extraction.extract_email_details("Invoice question")

    assert client.calls[0]["model"] == "gemini-test-model"


def test_extract_email_details_requires_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    def unexpected_client(_api_key: str, _timeout_ms: int) -> None:
        pytest.fail("The Gemini client must not be created without an API key.")

    monkeypatch.setattr(email_extraction, "_create_client", unexpected_client)

    with pytest.raises(llm.LLMConfigError, match="GEMINI_API_KEY"):
        email_extraction.extract_email_details("Hello")


def test_extract_email_details_maps_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = errors.ClientError(
        429,
        {"error": {"code": 429, "message": "Quota exceeded"}},
    )
    client = FakeClient(error=error)
    _patch_client(monkeypatch, client)

    with pytest.raises(llm.LLMRateLimitError, match="rate limit"):
        email_extraction.extract_email_details("Hello")
