from typing import Any

import pytest
from google.genai import errors

from ticket_api import llm


class FakeUsageMetadata:
    def __init__(
        self,
        prompt_token_count: int | None,
        candidates_token_count: int | None,
        total_token_count: int | None,
    ) -> None:
        self.prompt_token_count = prompt_token_count
        self.candidates_token_count = candidates_token_count
        self.total_token_count = total_token_count


class FakeResponse:
    def __init__(
        self,
        text: str | None = "A short Gemini response.",
        usage_metadata: FakeUsageMetadata | None = None,
    ) -> None:
        self.text = text
        self.usage_metadata = usage_metadata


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
        self.models = self

    def __enter__(self) -> "FakeClient":
        return self

    def __exit__(self, *_args: object) -> bool:
        self.closed = True
        return False

    def generate_content(self, **kwargs: Any) -> FakeResponse:
        self.last_call = kwargs

        if self.error is not None:
            raise self.error

        assert self.response is not None
        return self.response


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

    monkeypatch.setattr(llm, "_create_client", fake_create_client)
    return captured


def test_generate_text_returns_text_and_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    usage = FakeUsageMetadata(
        prompt_token_count=12,
        candidates_token_count=8,
        total_token_count=20,
    )
    client = FakeClient(response=FakeResponse(usage_metadata=usage))
    captured = _patch_client(monkeypatch, client)

    result = llm.generate_text(
        "Summarize this ticket.",
        system_instruction="Be brief.",
    )

    assert result.text == "A short Gemini response."
    assert result.prompt_tokens == 12
    assert result.output_tokens == 8
    assert result.total_tokens == 20
    assert captured["api_key"] == "test-api-key"
    assert captured["timeout_ms"] == llm.DEFAULT_TIMEOUT_MS
    assert client.closed is True
    assert client.last_call is not None
    assert client.last_call["contents"] == "Summarize this ticket."
    assert client.last_call["config"].system_instruction == "Be brief."


def test_generate_text_handles_empty_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(
        response=FakeResponse(text=None, usage_metadata=None),
    )
    _patch_client(monkeypatch, client)

    result = llm.generate_text("Summarize this ticket.")

    assert result.text == ""
    assert result.prompt_tokens is None
    assert result.output_tokens is None
    assert result.total_tokens is None


def test_generate_text_uses_configured_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_TIMEOUT_MS", "5000")
    client = FakeClient(response=FakeResponse())
    captured = _patch_client(monkeypatch, client)

    llm.generate_text("Summarize this ticket.")

    assert captured["timeout_ms"] == 5000


def test_generate_text_requires_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    def unexpected_client(_api_key: str, _timeout_ms: int) -> None:
        pytest.fail("The Gemini client must not be created without an API key.")

    monkeypatch.setattr(llm, "_create_client", unexpected_client)

    with pytest.raises(llm.LLMConfigError, match="GEMINI_API_KEY"):
        llm.generate_text("Summarize this ticket.")


def test_generate_text_maps_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = errors.ClientError(
        429,
        {"error": {"code": 429, "message": "Quota exceeded"}},
    )
    _patch_client(monkeypatch, FakeClient(error=error))

    with pytest.raises(llm.LLMRateLimitError, match="rate limit"):
        llm.generate_text("Summarize this ticket.")


def test_generate_text_maps_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_client(monkeypatch, FakeClient(error=TimeoutError("timed out")))

    with pytest.raises(llm.LLMTimeoutError, match="timed out"):
        llm.generate_text("Summarize this ticket.")


def test_generate_text_maps_other_api_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = errors.ServerError(
        503,
        {"error": {"code": 503, "message": "Service unavailable"}},
    )
    _patch_client(monkeypatch, FakeClient(error=error))

    with pytest.raises(llm.LLMAPIError, match="503"):
        llm.generate_text("Summarize this ticket.")
