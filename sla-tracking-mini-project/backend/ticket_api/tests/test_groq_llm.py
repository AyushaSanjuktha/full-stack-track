from typing import Any

import httpx
import pytest
from openai import APIStatusError, APITimeoutError, RateLimitError

from ticket_api import groq_llm


class FakeUsage:
    def __init__(
        self,
        input_tokens: int | None,
        output_tokens: int | None,
        total_tokens: int | None,
    ) -> None:
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.total_tokens = total_tokens


class FakeResponse:
    def __init__(
        self,
        output_text: str | None = "A short Groq response.",
        usage: FakeUsage | None = None,
    ) -> None:
        self.output_text = output_text
        self.usage = usage


class FakeClient:
    def __init__(
        self,
        response: FakeResponse | None = None,
        error: BaseException | None = None,
    ) -> None:
        self.response = response
        self.error = error
        self.last_call: dict[str, Any] | None = None
        self.closed = False
        self.responses = self

    def __enter__(self) -> "FakeClient":
        return self

    def __exit__(self, *_args: object) -> bool:
        self.closed = True
        return False

    def create(self, **kwargs: Any) -> FakeResponse:
        self.last_call = kwargs

        if self.error is not None:
            raise self.error

        assert self.response is not None
        return self.response


@pytest.fixture(autouse=True)
def groq_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-api-key")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.delenv("GROQ_BASE_URL", raising=False)
    monkeypatch.delenv("GROQ_TIMEOUT_SECONDS", raising=False)


def _request() -> httpx.Request:
    return httpx.Request("POST", "https://api.groq.com/openai/v1/responses")


def _response(status_code: int) -> httpx.Response:
    return httpx.Response(status_code, request=_request())


def _patch_client(
    monkeypatch: pytest.MonkeyPatch,
    client: FakeClient,
) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def fake_create_client(
        api_key: str,
        base_url: str,
        timeout_seconds: float,
    ) -> FakeClient:
        captured["api_key"] = api_key
        captured["base_url"] = base_url
        captured["timeout_seconds"] = timeout_seconds
        return client

    monkeypatch.setattr(groq_llm, "_create_client", fake_create_client)
    return captured


def test_generate_text_returns_text_and_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    usage = FakeUsage(input_tokens=15, output_tokens=9, total_tokens=24)
    client = FakeClient(response=FakeResponse(usage=usage))
    captured = _patch_client(monkeypatch, client)

    result = groq_llm.generate_text(
        "Summarize this ticket.",
        system_instruction="Be brief.",
    )

    assert result.text == "A short Groq response."
    assert result.prompt_tokens == 15
    assert result.output_tokens == 9
    assert result.total_tokens == 24
    assert captured["api_key"] == "test-api-key"
    assert captured["base_url"] == "https://api.groq.com/openai/v1"
    assert captured["timeout_seconds"] == groq_llm.DEFAULT_TIMEOUT_SECONDS
    assert client.closed is True
    assert client.last_call is not None
    assert client.last_call["input"] == "Summarize this ticket."
    assert client.last_call["instructions"] == "Be brief."
    assert client.last_call["model"] == groq_llm.DEFAULT_MODEL


def test_generate_text_handles_empty_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(response=FakeResponse(output_text=None, usage=None))
    _patch_client(monkeypatch, client)

    result = groq_llm.generate_text("Summarize this ticket.")

    assert result.text == ""
    assert result.prompt_tokens is None
    assert result.output_tokens is None
    assert result.total_tokens is None


def test_generate_text_uses_configured_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GROQ_MODEL", "test-groq-model")
    monkeypatch.setenv("GROQ_BASE_URL", "https://example.test/openai/v1")
    monkeypatch.setenv("GROQ_TIMEOUT_SECONDS", "12.5")

    client = FakeClient(response=FakeResponse())
    captured = _patch_client(monkeypatch, client)

    groq_llm.generate_text("Summarize this ticket.")

    assert captured["base_url"] == "https://example.test/openai/v1"
    assert captured["timeout_seconds"] == 12.5
    assert client.last_call is not None
    assert client.last_call["model"] == "test-groq-model"


def test_generate_text_requires_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    def unexpected_client(
        _api_key: str,
        _base_url: str,
        _timeout_seconds: float,
    ) -> None:
        pytest.fail("The Groq client must not be created without an API key.")

    monkeypatch.setattr(groq_llm, "_create_client", unexpected_client)

    with pytest.raises(groq_llm.LLMConfigError, match="GROQ_API_KEY"):
        groq_llm.generate_text("Summarize this ticket.")


def test_generate_text_maps_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = RateLimitError(
        "rate limit",
        response=_response(429),
        body={"error": {"message": "rate limit"}},
    )
    _patch_client(monkeypatch, FakeClient(error=error))

    with pytest.raises(groq_llm.LLMRateLimitError, match="rate limit"):
        groq_llm.generate_text("Summarize this ticket.")


def test_generate_text_maps_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_client(
        monkeypatch,
        FakeClient(error=APITimeoutError(request=_request())),
    )

    with pytest.raises(groq_llm.LLMTimeoutError, match="timed out"):
        groq_llm.generate_text("Summarize this ticket.")


def test_generate_text_displays_api_status_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = APIStatusError(
        "The model does not exist.",
        response=_response(400),
        body={"error": {"message": "The model does not exist."}},
    )
    _patch_client(monkeypatch, FakeClient(error=error))

    with pytest.raises(
        groq_llm.LLMAPIError,
        match=r"\(400\): The model does not exist\.",
    ):
        groq_llm.generate_text("Summarize this ticket.")
