import os
from collections.abc import AsyncIterator, Iterator
from typing import NoReturn

from google import genai
from google.genai import errors, types

from ticket_api import llm


# Activity 1's default (gemini-2.5-flash) is no longer available to new API
# keys, so streaming uses the same fallback as Activity 3 while honoring
# GEMINI_MODEL.
DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_SYSTEM_INSTRUCTION = llm.DEFAULT_SYSTEM_INSTRUCTION
DEFAULT_MAX_OUTPUT_TOKENS = 512

_STREAM_EXCEPTIONS: tuple[type[BaseException], ...] = (
    errors.APIError,
    *llm._TIMEOUT_EXCEPTIONS,
    *llm._HTTP_EXCEPTIONS,
)


def _model_name() -> str:
    return os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_MODEL


def _create_client(api_key: str, timeout_ms: int) -> genai.Client:
    return llm._create_client(api_key, timeout_ms)


def _build_config(system_instruction: str | None) -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        system_instruction=system_instruction or DEFAULT_SYSTEM_INSTRUCTION,
        temperature=0.2,
        max_output_tokens=DEFAULT_MAX_OUTPUT_TOKENS,
    )


def _chunk_text(chunk: types.GenerateContentResponse) -> str:
    return llm._response_text(chunk)


def _raise_mapped_error(exc: BaseException, timeout_ms: int) -> NoReturn:
    if isinstance(exc, errors.APIError):
        if exc.code == 429:
            raise llm.LLMRateLimitError(
                "Gemini rate limit reached. Please wait and try again later."
            ) from exc

        detail = exc.message or "request failed"
        raise llm.LLMAPIError(
            f"Gemini API request failed ({exc.code}): {detail}"
        ) from exc

    if isinstance(exc, llm._TIMEOUT_EXCEPTIONS):
        raise llm.LLMTimeoutError(
            f"Gemini request timed out after {timeout_ms} ms."
        ) from exc

    if isinstance(exc, llm._HTTP_EXCEPTIONS):
        raise llm.LLMAPIError(
            "Could not reach the Gemini API. Check your network connection."
        ) from exc

    raise exc


def _require_contents(contents: list[types.Content]) -> None:
    if not contents:
        raise ValueError("contents must not be empty")


def stream_contents(
    contents: list[types.Content],
    system_instruction: str | None = None,
) -> Iterator[str]:
    """Yield text chunks from Gemini for a multi-turn conversation."""
    _require_contents(contents)

    api_key = llm._require_api_key()
    model = _model_name()
    timeout_ms = llm._timeout_ms()
    config = _build_config(system_instruction)

    try:
        with _create_client(api_key, timeout_ms) as client:
            for chunk in client.models.generate_content_stream(
                model=model,
                contents=contents,
                config=config,
            ):
                text = _chunk_text(chunk)
                if text:
                    yield text
    except _STREAM_EXCEPTIONS as exc:
        _raise_mapped_error(exc, timeout_ms)


async def stream_contents_async(
    contents: list[types.Content],
    system_instruction: str | None = None,
) -> AsyncIterator[str]:
    """Yield text chunks from Gemini for a multi-turn conversation."""
    _require_contents(contents)

    api_key = llm._require_api_key()
    model = _model_name()
    timeout_ms = llm._timeout_ms()
    config = _build_config(system_instruction)
    client = _create_client(api_key, timeout_ms)

    try:
        async with client.aio:
            stream = await client.aio.models.generate_content_stream(
                model=model,
                contents=contents,
                config=config,
            )
            async for chunk in stream:
                text = _chunk_text(chunk)
                if text:
                    yield text
    except _STREAM_EXCEPTIONS as exc:
        _raise_mapped_error(exc, timeout_ms)
    finally:
        client.close()


def stream_text(
    user_prompt: str,
    system_instruction: str | None = None,
) -> Iterator[str]:
    """Yield text chunks from Gemini using synchronous streaming."""
    if not user_prompt or not user_prompt.strip():
        raise ValueError("user_prompt must not be empty")

    api_key = llm._require_api_key()
    model = _model_name()
    timeout_ms = llm._timeout_ms()
    config = _build_config(system_instruction)

    try:
        with _create_client(api_key, timeout_ms) as client:
            for chunk in client.models.generate_content_stream(
                model=model,
                contents=user_prompt,
                config=config,
            ):
                text = _chunk_text(chunk)
                if text:
                    yield text
    except _STREAM_EXCEPTIONS as exc:
        _raise_mapped_error(exc, timeout_ms)


async def stream_text_async(
    user_prompt: str,
    system_instruction: str | None = None,
) -> AsyncIterator[str]:
    """Yield text chunks from Gemini using asynchronous streaming."""
    if not user_prompt or not user_prompt.strip():
        raise ValueError("user_prompt must not be empty")

    api_key = llm._require_api_key()
    model = _model_name()
    timeout_ms = llm._timeout_ms()
    config = _build_config(system_instruction)
    client = _create_client(api_key, timeout_ms)

    try:
        async with client.aio:
            stream = await client.aio.models.generate_content_stream(
                model=model,
                contents=user_prompt,
                config=config,
            )
            async for chunk in stream:
                text = _chunk_text(chunk)
                if text:
                    yield text
    except _STREAM_EXCEPTIONS as exc:
        _raise_mapped_error(exc, timeout_ms)
    finally:
        client.close()
