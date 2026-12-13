import asyncio
from collections.abc import AsyncIterator

import pytest

from ticket_api import chat, llm
from ticket_api.schemas import ChatMessage, ChatRole


def _collect(messages: list[ChatMessage]) -> list[str]:
    async def collect() -> list[str]:
        return [frame async for frame in chat.stream_chat_sse(messages)]

    return asyncio.run(collect())


def test_to_gemini_contents_maps_roles_and_text() -> None:
    messages = [
        ChatMessage(role=ChatRole.USER, content="Hello"),
        ChatMessage(role=ChatRole.ASSISTANT, content="Hi there"),
        ChatMessage(role=ChatRole.USER, content="Reset my VPN"),
    ]

    contents = chat.to_gemini_contents(messages)

    assert [content.role for content in contents] == ["user", "model", "user"]
    assert contents[0].parts[0].text == "Hello"
    assert contents[1].parts[0].text == "Hi there"
    assert contents[2].parts[0].text == "Reset my VPN"


def test_to_gemini_contents_masks_pii_before_provider() -> None:
    original = "Email ayusha@example.com or call +91 9876543210."
    messages = [ChatMessage(role=ChatRole.USER, content=original)]

    contents = chat.to_gemini_contents(messages)

    assert contents[0].parts[0].text == "Email [EMAIL] or call [PHONE]."
    assert messages[0].content == original


def test_stream_chat_sse_masks_messages_before_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    async def fake_stream(
        contents: object,
        _system_instruction: str | None = None,
    ) -> AsyncIterator[str]:
        captured["contents"] = contents
        yield "ok"

    monkeypatch.setattr(chat.streaming, "stream_contents_async", fake_stream)
    original = "Email ayusha@example.com or call 9876543210."
    messages = [ChatMessage(role=ChatRole.USER, content=original)]

    _collect(messages)

    contents = captured["contents"]
    assert contents[0].parts[0].text == "Email [EMAIL] or call [PHONE]."
    assert messages[0].content == original


def test_sse_event_formats_frames() -> None:
    frame = chat.sse_event("delta", {"text": "Hello"})

    assert frame == 'event: delta\ndata: {"text": "Hello"}\n\n'


def test_stream_chat_sse_yields_deltas_then_done(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_stream(
        _contents: object,
        _system_instruction: str | None = None,
    ) -> AsyncIterator[str]:
        yield "Hello"
        yield " world"

    monkeypatch.setattr(chat.streaming, "stream_contents_async", fake_stream)

    frames = _collect([ChatMessage(role=ChatRole.USER, content="Hi")])

    assert frames == [
        'event: delta\ndata: {"text": "Hello"}\n\n',
        'event: delta\ndata: {"text": " world"}\n\n',
        "event: done\ndata: {}\n\n",
    ]


def test_stream_chat_sse_reports_llm_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_stream(
        _contents: object,
        _system_instruction: str | None = None,
    ) -> AsyncIterator[str]:
        yield "partial"
        raise llm.LLMRateLimitError("Gemini rate limit reached.")

    monkeypatch.setattr(chat.streaming, "stream_contents_async", fake_stream)

    frames = _collect([ChatMessage(role=ChatRole.USER, content="Hi")])

    assert frames[0] == 'event: delta\ndata: {"text": "partial"}\n\n'
    assert frames[1] == (
        'event: error\ndata: {"detail": "Gemini rate limit reached."}\n\n'
    )
    assert not any(frame.startswith("event: done") for frame in frames)


def test_stream_chat_sse_hides_unexpected_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_stream(
        _contents: object,
        _system_instruction: str | None = None,
    ) -> AsyncIterator[str]:
        raise RuntimeError("secret internal detail")
        yield ""  # pragma: no cover - keeps the function an async generator

    monkeypatch.setattr(chat.streaming, "stream_contents_async", fake_stream)

    frames = _collect([ChatMessage(role=ChatRole.USER, content="Hi")])

    assert frames == [
        f'event: error\ndata: {{"detail": "{chat.GENERIC_STREAM_ERROR}"}}\n\n'
    ]
