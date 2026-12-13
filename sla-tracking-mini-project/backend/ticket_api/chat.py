"""Helpers for the streaming support-chat endpoint."""

import json
import logging
from collections.abc import AsyncIterator

from google.genai import types

from ticket_api import llm, pii, streaming
from ticket_api.schemas import ChatMessage, ChatRole

logger = logging.getLogger(__name__)

CHAT_SYSTEM_INSTRUCTION = (
    "You are a concise support assistant for an employee ticket management "
    "system. Answer questions about workplace IT, HR, facilities, and finance "
    "issues. Keep replies short and practical. If you are unsure, say so and "
    "suggest contacting the support team."
)
GENERIC_STREAM_ERROR = "The AI assistant is unavailable. Please try again later."


def to_gemini_contents(messages: list[ChatMessage]) -> list[types.Content]:
    """Convert API chat messages into Gemini conversation contents."""
    return [
        types.Content(
            role="user" if message.role == ChatRole.USER else "model",
            parts=[types.Part.from_text(text=pii.mask_pii(message.content))],
        )
        for message in messages
    ]


def sse_event(event: str, data: dict[str, object]) -> str:
    """Format one Server-Sent Events frame."""
    payload = json.dumps(data)
    return f"event: {event}\ndata: {payload}\n\n"


async def stream_chat_sse(
    messages: list[ChatMessage],
) -> AsyncIterator[str]:
    """Stream one assistant reply as SSE events."""
    try:
        contents = to_gemini_contents(messages)
        async for text in streaming.stream_contents_async(
            contents,
            CHAT_SYSTEM_INSTRUCTION,
        ):
            yield sse_event("delta", {"text": text})
    except llm.LLMError as exc:
        yield sse_event("error", {"detail": str(exc)})
    except Exception:
        logger.exception("Unexpected failure while streaming chat")
        yield sse_event("error", {"detail": GENERIC_STREAM_ERROR})
    else:
        yield sse_event("done", {})
