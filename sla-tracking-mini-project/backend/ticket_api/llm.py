import os
from typing import Any

import httpx
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

try:
    import httpx2
except ImportError:  # pragma: no cover - the SDK can run with httpx only
    httpx2 = None  # type: ignore[assignment]


DEFAULT_MODEL = "gemini-2.5-flash"
DEFAULT_TIMEOUT_MS = 30_000
DEFAULT_SYSTEM_INSTRUCTION = (
    "You are a concise support assistant for an employee ticket management system."
)

_TIMEOUT_EXCEPTIONS: tuple[type[BaseException], ...] = (
    TimeoutError,
    httpx.TimeoutException,
)
_HTTP_EXCEPTIONS: tuple[type[BaseException], ...] = (httpx.HTTPError,)

if httpx2 is not None:
    _TIMEOUT_EXCEPTIONS += (httpx2.TimeoutException,)
    _HTTP_EXCEPTIONS += (httpx2.HTTPError,)


class LLMError(Exception):
    """Base class for user-facing Gemini failures."""


class LLMConfigError(LLMError):
    """Raised when Gemini configuration is missing or invalid."""


class LLMTimeoutError(LLMError):
    """Raised when a Gemini request exceeds the configured timeout."""


class LLMRateLimitError(LLMError):
    """Raised when Gemini rejects a request with HTTP 429."""


class LLMAPIError(LLMError):
    """Raised for other Gemini or network API failures."""


class LLMResult(BaseModel):
    text: str
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


def _require_api_key() -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()

    if not api_key:
        raise LLMConfigError(
            "GEMINI_API_KEY is not set. Set it in the environment before running."
        )

    return api_key


def _model_name() -> str:
    return os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_MODEL


def _timeout_ms() -> int:
    raw_value = os.getenv("GEMINI_TIMEOUT_MS", "").strip()

    if not raw_value:
        return DEFAULT_TIMEOUT_MS

    try:
        timeout_ms = int(raw_value)
    except ValueError as exc:
        raise LLMConfigError("GEMINI_TIMEOUT_MS must be a positive integer.") from exc

    if timeout_ms <= 0:
        raise LLMConfigError("GEMINI_TIMEOUT_MS must be a positive integer.")

    return timeout_ms


def validate_config() -> None:
    """Validate Gemini environment configuration without making a request."""
    _require_api_key()
    _model_name()
    _timeout_ms()


def _create_client(api_key: str, timeout_ms: int) -> genai.Client:
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=timeout_ms),
    )


def _token_count(response: types.GenerateContentResponse, field: str) -> int | None:
    usage = getattr(response, "usage_metadata", None)

    if usage is None:
        return None

    value: Any = getattr(usage, field, None)
    return value if isinstance(value, int) else None


def _response_text(response: types.GenerateContentResponse) -> str:
    try:
        return response.text or ""
    except (AttributeError, ValueError):
        return ""


def generate_text(
    user_prompt: str,
    system_instruction: str | None = None,
) -> LLMResult:
    """Generate text with Gemini and return the response plus token usage."""
    if not user_prompt or not user_prompt.strip():
        raise ValueError("user_prompt must not be empty")

    api_key = _require_api_key()
    model = _model_name()
    timeout_ms = _timeout_ms()

    config = types.GenerateContentConfig(
        system_instruction=system_instruction or DEFAULT_SYSTEM_INSTRUCTION,
        temperature=0.2,
        max_output_tokens=512,
    )

    try:
        with _create_client(api_key, timeout_ms) as client:
            response = client.models.generate_content(
                model=model,
                contents=user_prompt,
                config=config,
            )
    except errors.APIError as exc:
        if exc.code == 429:
            raise LLMRateLimitError(
                "Gemini rate limit reached. Please wait and try again later."
            ) from exc

        detail = exc.message or "request failed"
        raise LLMAPIError(
            f"Gemini API request failed ({exc.code}): {detail}"
        ) from exc
    except _TIMEOUT_EXCEPTIONS as exc:
        raise LLMTimeoutError(
            f"Gemini request timed out after {timeout_ms} ms."
        ) from exc
    except _HTTP_EXCEPTIONS as exc:
        raise LLMAPIError(
            "Could not reach the Gemini API. Check your network connection."
        ) from exc

    return LLMResult(
        text=_response_text(response),
        prompt_tokens=_token_count(response, "prompt_token_count"),
        output_tokens=_token_count(response, "candidates_token_count"),
        total_tokens=_token_count(response, "total_token_count"),
    )
