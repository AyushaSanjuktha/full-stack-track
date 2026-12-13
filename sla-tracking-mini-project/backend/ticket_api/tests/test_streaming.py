import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from google.genai import errors, types

from ticket_api import llm, streaming


class FakeChunk:
    def __init__(self, text: str | None) -> None:
        self.text = text


class FakeSyncModels:
    def __init__(
        self,
        chunks: list[FakeChunk] | None = None,
        error: BaseException | None = None,
    ) -> None:
        self.chunks = list(chunks or [])
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def generate_content_stream(self, **kwargs: Any) -> Iterator[FakeChunk]:
        self.calls.append(kwargs)
        return self._iterate()

    def _iterate(self) -> Iterator[FakeChunk]:
        if self.error is not None:
            raise self.error

        yield from self.chunks


class FakeAsyncModels:
    def __init__(
        self,
        chunks: list[FakeChunk] | None = None,
        error: BaseException | None = None,
    ) -> None:
        self.chunks = list(chunks or [])
        self.error = error
        self.calls: list[dict[str, Any]] = []

    async def generate_content_stream(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self._iterate()

    async def _iterate(self) -> Any:
        if self.error is not None:
            raise self.error

        for chunk in self.chunks:
            yield chunk


class FakeAsyncClient:
    def __init__(self, models: FakeAsyncModels | None = None) -> None:
        self.models = models or FakeAsyncModels()
        self.closed = False

    async def __aenter__(self) -> "FakeAsyncClient":
        return self

    async def __aexit__(self, *_args: object) -> bool:
        self.closed = True
        return False


class FakeClient:
    def __init__(
        self,
        sync_models: FakeSyncModels | None = None,
        async_models: FakeAsyncModels | None = None,
    ) -> None:
        self.models = sync_models or FakeSyncModels()
        self.aio = FakeAsyncClient(async_models)
        self.closed = False

    def __enter__(self) -> "FakeClient":
        return self

    def __exit__(self, *_args: object) -> bool:
        self.closed = True
        return False

    def close(self) -> None:
        self.closed = True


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

    monkeypatch.setattr(streaming, "_create_client", fake_create_client)
    return captured


def _collect_async(prompt: str) -> list[str]:
    async def collect() -> list[str]:
        return [chunk async for chunk in streaming.stream_text_async(prompt)]

    return asyncio.run(collect())


def test_stream_text_yields_chunks_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models = FakeSyncModels(
        chunks=[
            FakeChunk("Hello "),
            FakeChunk(None),
            FakeChunk(""),
            FakeChunk("world"),
        ]
    )
    client = FakeClient(sync_models=models)
    captured = _patch_client(monkeypatch, client)

    chunks = list(streaming.stream_text("prompt"))

    assert chunks == ["Hello ", "world"]
    assert captured["api_key"] == "test-api-key"
    assert captured["timeout_ms"] == llm.DEFAULT_TIMEOUT_MS
    assert client.closed is True

    call = models.calls[0]
    assert call["contents"] == "prompt"
    assert call["model"] == streaming.DEFAULT_MODEL
    config = call["config"]
    assert config.system_instruction == streaming.DEFAULT_SYSTEM_INSTRUCTION
    assert config.temperature == 0.2
    assert config.max_output_tokens == streaming.DEFAULT_MAX_OUTPUT_TOKENS


def test_stream_text_respects_gemini_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    models = FakeSyncModels(chunks=[FakeChunk("ok")])
    client = FakeClient(sync_models=models)
    _patch_client(monkeypatch, client)

    list(streaming.stream_text("prompt"))

    assert models.calls[0]["model"] == "gemini-test-model"


def test_stream_text_requires_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    def unexpected_client(_api_key: str, _timeout_ms: int) -> None:
        pytest.fail("The Gemini client must not be created without an API key.")

    monkeypatch.setattr(streaming, "_create_client", unexpected_client)

    with pytest.raises(llm.LLMConfigError, match="GEMINI_API_KEY"):
        list(streaming.stream_text("Hello"))


def test_stream_text_rejects_empty_prompt() -> None:
    with pytest.raises(ValueError, match="user_prompt"):
        list(streaming.stream_text("   "))


def test_stream_text_maps_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = errors.ClientError(
        429,
        {"error": {"code": 429, "message": "Quota exceeded"}},
    )
    client = FakeClient(sync_models=FakeSyncModels(error=error))
    _patch_client(monkeypatch, client)

    with pytest.raises(llm.LLMRateLimitError, match="rate limit"):
        list(streaming.stream_text("Hello"))

    assert client.closed is True


def test_stream_text_maps_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(sync_models=FakeSyncModels(error=TimeoutError("slow")))
    _patch_client(monkeypatch, client)

    with pytest.raises(llm.LLMTimeoutError, match="timed out"):
        list(streaming.stream_text("Hello"))


def test_stream_text_maps_api_error_without_exposing_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = errors.ServerError(
        500,
        {"error": {"code": 500, "message": "Internal failure"}},
    )
    client = FakeClient(sync_models=FakeSyncModels(error=error))
    _patch_client(monkeypatch, client)

    with pytest.raises(llm.LLMAPIError) as excinfo:
        list(streaming.stream_text("Hello"))

    message = str(excinfo.value)
    assert "500" in message
    assert "Internal failure" in message
    assert "test-api-key" not in message


def test_stream_text_async_yields_chunks_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models = FakeAsyncModels(
        chunks=[
            FakeChunk("Hello "),
            FakeChunk(None),
            FakeChunk(""),
            FakeChunk("world"),
        ]
    )
    client = FakeClient(async_models=models)
    captured = _patch_client(monkeypatch, client)

    chunks = _collect_async("prompt")

    assert chunks == ["Hello ", "world"]
    assert captured["api_key"] == "test-api-key"
    assert captured["timeout_ms"] == llm.DEFAULT_TIMEOUT_MS
    assert client.aio.closed is True
    assert client.closed is True

    call = models.calls[0]
    assert call["contents"] == "prompt"
    assert call["model"] == streaming.DEFAULT_MODEL
    config = call["config"]
    assert config.system_instruction == streaming.DEFAULT_SYSTEM_INSTRUCTION


def test_stream_text_async_respects_gemini_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    models = FakeAsyncModels(chunks=[FakeChunk("ok")])
    client = FakeClient(async_models=models)
    _patch_client(monkeypatch, client)

    _collect_async("prompt")

    assert models.calls[0]["model"] == "gemini-test-model"


def test_stream_text_async_maps_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = errors.ClientError(
        429,
        {"error": {"code": 429, "message": "Quota exceeded"}},
    )
    client = FakeClient(async_models=FakeAsyncModels(error=error))
    _patch_client(monkeypatch, client)

    with pytest.raises(llm.LLMRateLimitError, match="rate limit"):
        _collect_async("Hello")

    assert client.aio.closed is True
    assert client.closed is True


def test_stream_text_async_maps_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(async_models=FakeAsyncModels(error=TimeoutError("slow")))
    _patch_client(monkeypatch, client)

    with pytest.raises(llm.LLMTimeoutError, match="timed out"):
        _collect_async("Hello")


def test_stream_text_async_rejects_empty_prompt() -> None:
    with pytest.raises(ValueError, match="user_prompt"):
        _collect_async("")


def _contents() -> list[Any]:
    return [
        types.Content(
            role="user",
            parts=[types.Part.from_text(text="Hello")],
        )
    ]


def test_stream_contents_yields_chunks_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models = FakeSyncModels(
        chunks=[FakeChunk("One "), FakeChunk(None), FakeChunk("two")]
    )
    client = FakeClient(sync_models=models)
    _patch_client(monkeypatch, client)

    chunks = list(streaming.stream_contents(_contents()))

    assert chunks == ["One ", "two"]
    assert models.calls[0]["contents"] == _contents()
    assert models.calls[0]["model"] == streaming.DEFAULT_MODEL
    assert client.closed is True


def test_stream_contents_rejects_empty_list() -> None:
    with pytest.raises(ValueError, match="contents"):
        list(streaming.stream_contents([]))


def test_stream_contents_async_yields_chunks_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models = FakeAsyncModels(
        chunks=[FakeChunk("One "), FakeChunk(None), FakeChunk("two")]
    )
    client = FakeClient(async_models=models)
    _patch_client(monkeypatch, client)

    async def collect() -> list[str]:
        return [
            chunk
            async for chunk in streaming.stream_contents_async(_contents())
        ]

    chunks = asyncio.run(collect())

    assert chunks == ["One ", "two"]
    assert models.calls[0]["contents"] == _contents()
    assert client.aio.closed is True
    assert client.closed is True


def test_stream_contents_async_rejects_empty_list() -> None:
    async def collect() -> list[str]:
        return [
            chunk async for chunk in streaming.stream_contents_async([])
        ]

    with pytest.raises(ValueError, match="contents"):
        asyncio.run(collect())
